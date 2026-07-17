"""Load dbt manifest.json files into MetricAsset objects.

SQL preference per model node: ``compiled_code``/``compiled_sql`` when present,
otherwise ``raw_code`` with trivial jinja resolved (``ref``, ``source``,
``config``, ``var``). Anything still containing jinja after that yields
``compiled_sql=""`` plus a ``metriccourt_unrenderable`` meta flag — a single
bad node never aborts the manifest load.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from metriccourt.domain import LineageInfo, MetricAsset

_JINJA_EXPR_RE = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}", re.DOTALL)
_JINJA_COMMENT_RE = re.compile(r"\{#.*?#\}", re.DOTALL)
_STRING_LITERAL_RE = re.compile(r"""(['"])(.*?)\1""", re.DOTALL)
_MISSING = object()


def load_assets(manifest_path: Path, dialect: str) -> list[MetricAsset]:
    """Load dbt model nodes from a manifest.json into MetricAsset objects.

    The loader is intentionally forgiving at node level: a malformed or
    unrenderable model becomes an asset with empty compiled_sql and a
    metriccourt_unrenderable flag instead of aborting the whole manifest load.
    """

    manifest = _load_manifest(manifest_path)
    nodes = _as_mapping(manifest.get("nodes"))
    resolver = _RelationResolver(manifest)

    assets: list[MetricAsset] = []
    for manifest_key, node_value in nodes.items():
        node = _as_mapping(node_value)
        unique_id = str(node.get("unique_id") or manifest_key)

        if not _is_model_node(unique_id, node):
            continue

        try:
            assets.append(_build_asset(unique_id, node, manifest, resolver, dialect))
        except Exception as exc:  # pragma: no cover - defensive by design
            meta = _extract_meta(node)
            meta["metriccourt_unrenderable"] = True
            meta["metriccourt_loader_error"] = str(exc)

            try:
                lineage = _build_lineage(unique_id, manifest)
            except Exception:
                lineage = LineageInfo()

            assets.append(
                MetricAsset(
                    asset_id=unique_id,
                    name=str(node.get("name") or _name_from_unique_id(unique_id)),
                    datahub_urn=None,
                    dbt_unique_id=unique_id,
                    sql_path=_optional_str(
                        node.get("original_file_path")
                        or node.get("path")
                        or node.get("file_path")
                    ),
                    compiled_sql="",
                    dialect=dialect,
                    lineage=lineage,
                    meta=meta,
                )
            )

    return assets


def build_schema_dict(manifest_path: Path) -> dict:
    """Build a sqlglot-friendly schema dict from manifest columns.

    Returns ``{relation_name: {column_name: dtype}}`` over both nodes and
    sources. Relations without column metadata are still represented with an
    empty dict when relation_name exists.
    """

    manifest = _load_manifest(manifest_path)
    schema: dict[str, dict[str, str]] = {}

    for collection_name in ("nodes", "sources"):
        collection = _as_mapping(manifest.get(collection_name))
        for value in collection.values():
            obj = _as_mapping(value)
            relation_name = _relation_name(obj, allow_fallback=False)
            if relation_name is None:
                continue

            columns = _columns_dict(obj.get("columns"))
            existing = schema.setdefault(relation_name, {})
            existing.update(columns)

    return schema


def _build_asset(
    unique_id: str,
    node: Mapping[str, Any],
    manifest: Mapping[str, Any],
    resolver: "_RelationResolver",
    dialect: str,
) -> MetricAsset:
    compiled_sql, unrenderable = _compiled_sql_for_node(
        unique_id=unique_id,
        node=node,
        manifest=manifest,
        resolver=resolver,
    )

    meta = _extract_meta(node)
    if unrenderable:
        meta["metriccourt_unrenderable"] = True

    return MetricAsset(
        asset_id=unique_id,
        name=str(node.get("name") or _name_from_unique_id(unique_id)),
        datahub_urn=None,
        dbt_unique_id=unique_id,
        sql_path=_optional_str(
            node.get("original_file_path") or node.get("path") or node.get("file_path")
        ),
        compiled_sql=compiled_sql,
        dialect=dialect,
        lineage=_build_lineage(unique_id, manifest),
        meta=meta,
    )


def _compiled_sql_for_node(
    *,
    unique_id: str,
    node: Mapping[str, Any],
    manifest: Mapping[str, Any],
    resolver: "_RelationResolver",
) -> tuple[str, bool]:
    for key in ("compiled_code", "compiled_sql"):
        if key in node and node.get(key) is not None:
            sql = str(node.get(key) or "")
            if _contains_unrendered_jinja(sql):
                return "", True
            return sql, False

    raw_sql = node.get("raw_code")
    if raw_sql is None:
        raw_sql = node.get("raw_sql")

    if raw_sql is None:
        return "", False

    try:
        rendered = _render_raw_sql(
            raw_sql=str(raw_sql),
            unique_id=unique_id,
            manifest=manifest,
            resolver=resolver,
        )
    except Exception:
        return "", True

    if _contains_unrendered_jinja(rendered):
        return "", True

    return rendered, False


def _render_raw_sql(
    *,
    raw_sql: str,
    unique_id: str,
    manifest: Mapping[str, Any],
    resolver: "_RelationResolver",
) -> str:
    sql = _JINJA_COMMENT_RE.sub("", raw_sql)

    def replace_expr(match: re.Match[str]) -> str:
        original = match.group(0)
        expr = match.group(1).strip()

        if _looks_like_call(expr, "config"):
            return ""

        if expr == "this":
            return resolver.relation_for_uid(unique_id) or original

        ref_args = _parse_call_args(expr, "ref")
        if ref_args is not None:
            relation = resolver.resolve_ref(unique_id, ref_args)
            return relation or original

        source_args = _parse_call_args(expr, "source")
        if source_args is not None:
            relation = resolver.resolve_source(unique_id, source_args)
            return relation or original

        var_args = _parse_call_args(expr, "var")
        if var_args is not None and var_args:
            default = var_args[1] if len(var_args) > 1 else _MISSING
            found, value = _lookup_var(manifest, str(var_args[0]), default=default)
            if found:
                return _render_var_value(value)
            return original

        return original

    return _JINJA_EXPR_RE.sub(replace_expr, sql)


def _parse_call_args(expr: str, function_name: str) -> list[Any] | None:
    if not _looks_like_call(expr, function_name):
        return None

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return _parse_call_args_fallback(expr, function_name)

    call = tree.body
    if not isinstance(call, ast.Call):
        return None
    if not isinstance(call.func, ast.Name) or call.func.id != function_name:
        return None

    args: list[Any] = []
    for arg in call.args:
        try:
            args.append(ast.literal_eval(arg))
        except (ValueError, TypeError, SyntaxError):
            return _parse_call_args_fallback(expr, function_name)

    return args


def _parse_call_args_fallback(expr: str, function_name: str) -> list[str] | None:
    pattern = rf"^{re.escape(function_name)}\s*\((.*)\)\s*$"
    match = re.match(pattern, expr, flags=re.DOTALL)
    if not match:
        return None

    body = match.group(1)
    return [
        _safe_literal_eval_string(string_match.group(0), string_match.group(2))
        for string_match in _STRING_LITERAL_RE.finditer(body)
    ]


def _looks_like_call(expr: str, function_name: str) -> bool:
    return re.match(rf"^{re.escape(function_name)}\s*\(", expr, flags=re.DOTALL) is not None


def _safe_literal_eval_string(raw_literal: str, fallback: str) -> str:
    try:
        value = ast.literal_eval(raw_literal)
    except (ValueError, SyntaxError):
        return fallback
    return str(value)


def _render_var_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)


def _lookup_var(
    manifest: Mapping[str, Any],
    var_name: str,
    *,
    default: Any = _MISSING,
) -> tuple[bool, Any]:
    metadata = _as_mapping(manifest.get("metadata"))
    project_name = metadata.get("project_name")

    for vars_map in _vars_candidates(manifest):
        if var_name in vars_map:
            return True, vars_map[var_name]

        if project_name is not None:
            project_vars = _as_mapping(vars_map.get(str(project_name)))
            if var_name in project_vars:
                return True, project_vars[var_name]

        global_vars = _as_mapping(vars_map.get("global"))
        if var_name in global_vars:
            return True, global_vars[var_name]

    if default is not _MISSING:
        return True, default

    return False, None


def _vars_candidates(manifest: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    metadata = _as_mapping(manifest.get("metadata"))
    project = _as_mapping(manifest.get("project"))
    dbt_project = _as_mapping(manifest.get("dbt_project"))

    raw_candidates = (
        metadata.get("vars"),
        metadata.get("project_vars"),
        manifest.get("vars"),
        project.get("vars"),
        dbt_project.get("vars"),
    )

    candidates: list[Mapping[str, Any]] = []
    for raw in raw_candidates:
        coerced = _coerce_mapping(raw)
        if coerced:
            candidates.append(coerced)

    return candidates


def _coerce_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, Mapping):
            return parsed
    return {}


class _RelationResolver:
    def __init__(self, manifest: Mapping[str, Any]) -> None:
        self.manifest = manifest
        self.nodes = _as_mapping(manifest.get("nodes"))
        self.sources = _as_mapping(manifest.get("sources"))

        self._relations_by_uid: dict[str, str] = {}
        self._refs_by_name: dict[str, list[str]] = {}
        self._refs_by_package_and_name: dict[tuple[str, str], list[str]] = {}
        self._sources_by_name: dict[tuple[str, str], list[str]] = {}
        self._sources_by_package_and_name: dict[tuple[str, str, str], list[str]] = {}

        self._index_nodes()
        self._index_sources()

    def relation_for_uid(self, unique_id: str) -> str | None:
        return self._relations_by_uid.get(unique_id)

    def resolve_ref(self, context_uid: str, args: list[Any]) -> str | None:
        if not args:
            return None

        package_name: str | None = None
        model_name: str

        if len(args) >= 2:
            package_name = str(args[0])
            model_name = str(args[1])
        else:
            model_name = str(args[0])

        for parent_uid in _direct_parent_ids(context_uid, self.manifest):
            if parent_uid in self.nodes and self._node_matches_ref(
                parent_uid,
                model_name=model_name,
                package_name=package_name,
            ):
                relation = self.relation_for_uid(parent_uid)
                if relation:
                    return relation

        if package_name is not None:
            candidates = self._refs_by_package_and_name.get((package_name, model_name), [])
        else:
            candidates = self._refs_by_name.get(model_name, [])
            if len(candidates) > 1:
                context_package = _package_from_unique_id(context_uid)
                same_package = [
                    uid
                    for uid in candidates
                    if _node_package(self.nodes.get(uid), uid) == context_package
                ]
                if len(same_package) == 1:
                    candidates = same_package

        return self._single_relation(candidates)

    def resolve_source(self, context_uid: str, args: list[Any]) -> str | None:
        if len(args) < 2:
            return None

        source_name = str(args[0])
        table_name = str(args[1])

        for parent_uid in _direct_parent_ids(context_uid, self.manifest):
            if parent_uid in self.sources and self._source_matches(
                parent_uid,
                source_name=source_name,
                table_name=table_name,
            ):
                relation = self.relation_for_uid(parent_uid)
                if relation:
                    return relation

        candidates = self._sources_by_name.get((source_name, table_name), [])
        return self._single_relation(candidates)

    def _index_nodes(self) -> None:
        for unique_id, node_value in self.nodes.items():
            uid = str(unique_id)
            node = _as_mapping(node_value)

            relation = _relation_name(node, allow_fallback=True)
            if relation:
                self._relations_by_uid[uid] = relation

            for name in _node_ref_names(node):
                self._register(self._refs_by_name, name, uid)
                package = _node_package(node, uid)
                if package:
                    self._register(self._refs_by_package_and_name, (package, name), uid)

    def _index_sources(self) -> None:
        for unique_id, source_value in self.sources.items():
            uid = str(unique_id)
            source = _as_mapping(source_value)

            relation = _relation_name(source, allow_fallback=True)
            if relation:
                self._relations_by_uid[uid] = relation

            source_name = source.get("source_name")
            table_name = source.get("name") or source.get("identifier")
            package = source.get("package_name") or _package_from_unique_id(uid)

            if source_name is None or table_name is None:
                continue

            source_key = (str(source_name), str(table_name))
            self._register(self._sources_by_name, source_key, uid)

            if package:
                package_key = (str(package), str(source_name), str(table_name))
                self._register(self._sources_by_package_and_name, package_key, uid)

    def _node_matches_ref(
        self,
        unique_id: str,
        *,
        model_name: str,
        package_name: str | None,
    ) -> bool:
        node = _as_mapping(self.nodes.get(unique_id))
        if package_name is not None and _node_package(node, unique_id) != package_name:
            return False
        return model_name in _node_ref_names(node)

    def _source_matches(
        self,
        unique_id: str,
        *,
        source_name: str,
        table_name: str,
    ) -> bool:
        source = _as_mapping(self.sources.get(unique_id))

        candidate_source_name = source.get("source_name")
        candidate_table_names = {
            str(value)
            for value in (source.get("name"), source.get("identifier"))
            if value is not None
        }

        return (
            candidate_source_name is not None
            and str(candidate_source_name) == source_name
            and table_name in candidate_table_names
        )

    def _single_relation(self, candidates: list[str]) -> str | None:
        unique_candidates = list(dict.fromkeys(candidates))
        relations = [
            relation
            for uid in unique_candidates
            if (relation := self.relation_for_uid(uid)) is not None
        ]
        unique_relations = list(dict.fromkeys(relations))

        if len(unique_relations) == 1:
            return unique_relations[0]

        return None

    @staticmethod
    def _register(index: dict[Any, list[str]], key: Any, unique_id: str) -> None:
        bucket = index.setdefault(key, [])
        if unique_id not in bucket:
            bucket.append(unique_id)


def _build_lineage(unique_id: str, manifest: Mapping[str, Any]) -> LineageInfo:
    return LineageInfo(
        direct_upstreams=_direct_parent_ids(unique_id, manifest),
        leaf_sources=_leaf_source_ids(unique_id, manifest),
        datahub_upstreams=(),
    )


def _direct_parent_ids(unique_id: str, manifest: Mapping[str, Any]) -> tuple[str, ...]:
    parent_map = _as_mapping(manifest.get("parent_map"))

    if unique_id in parent_map:
        return _tuple_of_str(parent_map.get(unique_id))

    nodes = _as_mapping(manifest.get("nodes"))
    node = _as_mapping(nodes.get(unique_id))
    depends_on = _as_mapping(node.get("depends_on"))

    return _tuple_of_str(depends_on.get("nodes"))


def _leaf_source_ids(unique_id: str, manifest: Mapping[str, Any]) -> tuple[str, ...]:
    leaves: list[str] = []
    visited: set[str] = set()

    def walk(current_uid: str) -> None:
        for parent_uid in _direct_parent_ids(current_uid, manifest):
            if parent_uid in visited:
                continue
            visited.add(parent_uid)

            if _is_source_or_seed(parent_uid, manifest):
                if parent_uid not in leaves:
                    leaves.append(parent_uid)
                continue

            walk(parent_uid)

    walk(unique_id)
    return tuple(leaves)


def _is_source_or_seed(unique_id: str, manifest: Mapping[str, Any]) -> bool:
    if unique_id.startswith("source.") or unique_id.startswith("seed."):
        return True

    sources = _as_mapping(manifest.get("sources"))
    if unique_id in sources:
        return True

    nodes = _as_mapping(manifest.get("nodes"))
    node = _as_mapping(nodes.get(unique_id))
    return str(node.get("resource_type") or "").lower() == "seed"


def _columns_dict(columns_value: Any) -> dict[str, str]:
    if isinstance(columns_value, Mapping):
        iterable = columns_value.items()
    elif isinstance(columns_value, list):
        iterable = ((None, item) for item in columns_value)
    else:
        return {}

    columns: dict[str, str] = {}

    for key, column_value in iterable:
        if isinstance(column_value, Mapping):
            name_value = column_value.get("name") or key
            dtype_value = (
                column_value.get("data_type")
                or column_value.get("dtype")
                or column_value.get("type")
                or "UNKNOWN"
            )
        else:
            name_value = key
            dtype_value = column_value or "UNKNOWN"

        if name_value is None:
            continue

        columns[str(name_value)] = str(dtype_value)

    return columns


def _relation_name(obj: Mapping[str, Any], *, allow_fallback: bool) -> str | None:
    for key in ("relation_name", "quoted_relation_name"):
        value = obj.get(key)
        if value is not None and value != "":
            return str(value)

    if not allow_fallback:
        return None

    identifier = obj.get("identifier") or obj.get("alias") or obj.get("name")
    if identifier is None:
        return None

    database = obj.get("database")
    schema = obj.get("schema")

    parts = [part for part in (database, schema, identifier) if part not in (None, "")]
    return ".".join(str(part) for part in parts)


def _node_ref_names(node: Mapping[str, Any]) -> set[str]:
    return {
        str(value)
        for value in (node.get("name"), node.get("alias"), node.get("identifier"))
        if value is not None
    }


def _node_package(node_value: Any, unique_id: str) -> str | None:
    node = _as_mapping(node_value)
    package = node.get("package_name")
    if package is not None:
        return str(package)
    return _package_from_unique_id(unique_id)


def _package_from_unique_id(unique_id: str) -> str | None:
    parts = unique_id.split(".")
    if len(parts) >= 3:
        return parts[1]
    return None


def _extract_meta(node: Mapping[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {}

    config_meta = _as_mapping(_as_mapping(node.get("config")).get("meta"))
    if config_meta:
        meta.update(config_meta)

    node_meta = _as_mapping(node.get("meta"))
    if node_meta:
        meta.update(node_meta)

    return dict(meta)


def _contains_unrendered_jinja(sql: str) -> bool:
    return "{{" in sql or "{%" in sql


def _is_model_node(unique_id: str, node: Mapping[str, Any]) -> bool:
    resource_type = node.get("resource_type")
    if resource_type is not None:
        return str(resource_type).lower() == "model"
    return unique_id.startswith("model.")


def _name_from_unique_id(unique_id: str) -> str:
    return unique_id.split(".")[-1] if unique_id else ""


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _tuple_of_str(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value if item is not None)
    return ()


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}


def _load_manifest(manifest_path: Path) -> Mapping[str, Any]:
    with Path(manifest_path).open("r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    if not isinstance(manifest, Mapping):
        raise ValueError(f"dbt manifest must be a JSON object: {manifest_path}")

    return manifest
