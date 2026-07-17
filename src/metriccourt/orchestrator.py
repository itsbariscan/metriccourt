"""MetricCourt orchestration glue.

This module (together with :mod:`metriccourt.cli`) is the one place that may
wire the source, analysis, diff, and optional narration/write-back/agent/report
layers together. Optional layers are imported lazily inside functions; when a
layer is not installed the corresponding ``RunResult`` field stays ``None``.

The live-execution layer is cut for the demo: when ``demo/expected_numbers.yml``
exists its hand-verified rows are copied into ``execution_samples`` and
labelled as seed-verified.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from metriccourt.analysis.extract import extract_semantics
from metriccourt.analysis.semantics import TableProfile
from metriccourt.diff.engine import DiffContext, compare_asset_to_canonical
from metriccourt.domain import (
    AgentResult,
    AssetVerdict,
    DataHubWritebackResult,
    ExecutionSample,
    MetricAsset,
    MetricSpec,
    MetricVerdict,
    RunResult,
)
from metriccourt.sources.dbt_manifest import load_assets
from metriccourt.util.logging import get_logger
from metriccourt.util.paths import ensure_out_dir, make_run_id

LOGGER = get_logger(__name__)


def run_metriccourt(
    metric_name: str,
    config_path: Path,
    manifest_path: Path,
    out_dir: Path,
    datahub_url: str | None = None,
    write_back: bool = False,
    analytics_agent: bool = False,
    no_llm: bool = False,
) -> RunResult:
    """Run MetricCourt for one metric and persist the run artifacts.

    Always writes ``out_dir/run_result.json``; additionally writes
    ``out_dir/index.html`` when the report layer is installed.
    """
    config_path = Path(config_path)
    manifest_path = Path(manifest_path)
    out_dir = ensure_out_dir(Path(out_dir))

    generated_at = datetime.now(timezone.utc)
    run_id = make_run_id(metric_name, generated_at)

    config = _load_yaml_mapping(config_path)
    dialect = str(config.get("dialect") or config.get("default_dialect") or "postgres")

    metric_config = _metric_config(metric_name, config)
    metric_spec = _metric_spec(metric_name, metric_config)

    LOGGER.info("loading dbt assets from %s", manifest_path)
    assets = load_assets(manifest_path, dialect=dialect)
    if not assets:
        raise ValueError(f"No dbt assets were loaded from manifest: {manifest_path}")

    manifest = _load_json_mapping(manifest_path)
    tags_by_uid = _tags_by_unique_id(manifest)

    canonical_asset = _find_canonical_asset(metric_spec, metric_name, assets)
    candidate_assets = _select_candidate_assets(
        metric_config, assets, canonical_asset, tags_by_uid
    )
    LOGGER.info(
        "canonical=%s candidates=%d",
        canonical_asset.dbt_unique_id or canonical_asset.name,
        len(candidate_assets),
    )

    table_profiles = build_table_profiles(manifest)

    canonical_semantics = extract_semantics(canonical_asset, table_profiles)
    context = DiffContext(
        metric=metric_spec,
        table_profiles=table_profiles,
        required_filter_concepts=metric_spec.required_filter_concepts,
    )

    asset_verdicts: list[AssetVerdict] = []
    for candidate_asset in candidate_assets:
        candidate_semantics = extract_semantics(candidate_asset, table_profiles)
        asset_verdicts.append(
            compare_asset_to_canonical(
                canonical=canonical_semantics,
                candidate=candidate_semantics,
                context=context,
            )
        )

    metric_verdict = MetricVerdict(
        metric=metric_spec,
        canonical_asset=canonical_asset,
        canonical_semantics=canonical_semantics,
        asset_verdicts=tuple(asset_verdicts),
        canonical_definition_markdown=_canonical_definition_markdown(
            metric_spec, canonical_asset
        ),
        canonical_sql=canonical_asset.compiled_sql,
    )

    execution_samples = _load_execution_samples(
        metric_name=metric_name,
        config_path=config_path,
        assets=(canonical_asset, *candidate_assets),
    )

    run_result = RunResult(
        run_id=run_id,
        metric_verdict=metric_verdict,
        execution_samples=execution_samples,
        datahub_writeback=None,
        analytics_agent=None,
        llm_used=False,
        generated_at=generated_at,
    )

    if not no_llm:
        run_result = _maybe_narrate(run_result, no_llm=no_llm)

    if write_back:
        run_result = _maybe_write_back(run_result, datahub_url=datahub_url)

    if analytics_agent:
        run_result = _maybe_run_analytics_agent(
            run_result,
            metric_name=metric_name,
            datahub_url=datahub_url,
            out_dir=out_dir,
            no_llm=no_llm,
        )

    record_path = out_dir / "run_result.json"
    record_path.write_text(run_result.model_dump_json(indent=2), encoding="utf-8")
    LOGGER.info("wrote %s", record_path)

    _maybe_render_html_report(run_result, out_dir)

    return run_result


# ---------------------------------------------------------------------------
# config


def _load_yaml_mapping(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected a YAML mapping at {path}, got {type(data).__name__}")
    return data


def _load_json_mapping(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def _metric_config(metric_name: str, config: dict[str, Any]) -> dict[str, Any]:
    metrics = config.get("metrics") or {}

    if isinstance(metrics, dict):
        candidate = metrics.get(metric_name)
        if isinstance(candidate, dict):
            return candidate
    elif isinstance(metrics, list):
        for item in metrics:
            if isinstance(item, dict) and item.get("name") == metric_name:
                return item

    known = (
        sorted(metrics) if isinstance(metrics, dict) else
        sorted(str(item.get("name")) for item in metrics if isinstance(item, dict))
    )
    raise ValueError(
        f"Metric {metric_name!r} not found in config; known metrics: {known}"
    )


def _metric_spec(metric_name: str, metric_config: dict[str, Any]) -> MetricSpec:
    spec = MetricSpec(
        name=str(metric_config.get("name") or metric_name),
        owner=metric_config.get("owner"),
        canonical_asset_name=metric_config.get("canonical_asset_name"),
        canonical_dbt_unique_id=metric_config.get("canonical_dbt_unique_id"),
        grain=metric_config.get("grain"),
        required_filter_concepts=_string_tuple(
            metric_config.get("required_filter_concepts")
        ),
        source_assets=_string_tuple(metric_config.get("source_assets")),
    )
    if not spec.canonical_dbt_unique_id and not spec.canonical_asset_name:
        raise ValueError(
            f"Metric {metric_name!r} must define canonical_dbt_unique_id "
            "or canonical_asset_name"
        )
    return spec


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)


# ---------------------------------------------------------------------------
# asset selection


def _find_canonical_asset(
    metric_spec: MetricSpec, metric_name: str, assets: list[MetricAsset]
) -> MetricAsset:
    by_uid = {asset.dbt_unique_id: asset for asset in assets if asset.dbt_unique_id}
    by_name = {asset.name: asset for asset in assets}

    if metric_spec.canonical_dbt_unique_id in by_uid:
        return by_uid[metric_spec.canonical_dbt_unique_id]
    if metric_spec.canonical_asset_name in by_name:
        return by_name[metric_spec.canonical_asset_name]

    # Deterministic conventional fallback so smaller manifests (for example the
    # toy fixture manifest) still resolve a canonical asset for the metric.
    for fallback in (f"fct_{metric_name}", f"mart_{metric_name}"):
        if fallback in by_name:
            LOGGER.warning(
                "canonical asset %s/%s not in manifest; falling back to %s",
                metric_spec.canonical_dbt_unique_id,
                metric_spec.canonical_asset_name,
                fallback,
            )
            return by_name[fallback]

    raise ValueError(
        f"Canonical asset for metric {metric_name!r} not found. Looked for "
        f"{metric_spec.canonical_dbt_unique_id!r} / "
        f"{metric_spec.canonical_asset_name!r}. Available: {sorted(by_name)}"
    )


def _select_candidate_assets(
    metric_config: dict[str, Any],
    assets: list[MetricAsset],
    canonical_asset: MetricAsset,
    tags_by_uid: dict[str, tuple[str, ...]],
) -> tuple[MetricAsset, ...]:
    """Select candidate assets by config-listed model names, unique ids, or tags."""
    names, unique_ids, tags = _candidate_selector(metric_config)

    selected: list[MetricAsset] = []
    for asset in assets:
        if asset.asset_id == canonical_asset.asset_id:
            continue
        asset_tags = tags_by_uid.get(asset.dbt_unique_id or asset.asset_id, ())
        if (
            asset.name in names
            or (asset.dbt_unique_id or "") in unique_ids
            or any(tag in tags for tag in asset_tags)
        ):
            selected.append(asset)

    return tuple(selected)


def _candidate_selector(
    metric_config: dict[str, Any],
) -> tuple[set[str], set[str], set[str]]:
    names: set[str] = set()
    unique_ids: set[str] = set()
    tags: set[str] = set()

    names.update(_string_tuple(metric_config.get("candidate_model_names")))
    unique_ids.update(_string_tuple(metric_config.get("candidate_dbt_unique_ids")))
    tags.update(_string_tuple(metric_config.get("candidate_tags")))

    candidates = metric_config.get("candidates")
    if isinstance(candidates, dict):
        names.update(_string_tuple(candidates.get("names")))
        unique_ids.update(_string_tuple(candidates.get("unique_ids")))
        tags.update(_string_tuple(candidates.get("tags")))
    elif isinstance(candidates, list):
        names.update(_string_tuple(candidates))

    return names, unique_ids, tags


def _tags_by_unique_id(manifest: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    tags: dict[str, tuple[str, ...]] = {}
    nodes = manifest.get("nodes") or {}
    if not isinstance(nodes, dict):
        return tags
    for unique_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        node_tags = node.get("tags") or (node.get("config") or {}).get("tags") or []
        if isinstance(node_tags, list):
            tags[str(unique_id)] = tuple(str(tag) for tag in node_tags)
    return tags


# ---------------------------------------------------------------------------
# table profiles (from the manifest's dbt `unique` tests)


def _canon_relation(relation: str) -> str:
    for quote in ('"', "`", "[", "]"):
        relation = relation.replace(quote, "")
    return relation.strip().lower()


def build_table_profiles(manifest: dict[str, Any]) -> dict[str, TableProfile]:
    """Derive per-relation unique keys from dbt ``unique`` test nodes."""
    nodes = manifest.get("nodes") or {}
    if not isinstance(nodes, dict):
        return {}

    unique_keys: dict[str, set[tuple[str, ...]]] = {}

    for node in nodes.values():
        if not isinstance(node, dict) or node.get("resource_type") != "test":
            continue
        test_metadata = node.get("test_metadata") or {}
        if str(test_metadata.get("name") or "").lower() != "unique":
            continue

        column = node.get("column_name") or (test_metadata.get("kwargs") or {}).get(
            "column_name"
        )
        if not column:
            continue

        attached = node.get("attached_node")
        if not attached:
            depends = (node.get("depends_on") or {}).get("nodes") or []
            attached = depends[0] if depends else None

        target = nodes.get(attached or "")
        if not isinstance(target, dict):
            continue

        relation = _canon_relation(str(target.get("relation_name") or ""))
        if not relation:
            continue

        unique_keys.setdefault(relation, set()).add((str(column).lower(),))

    return {
        relation: TableProfile(
            relation=relation,
            unique_keys=tuple(sorted(keys)),
            source="dbt_tests",
        )
        for relation, keys in sorted(unique_keys.items())
    }


# ---------------------------------------------------------------------------
# canonical definition + execution samples


def _canonical_definition_markdown(
    metric_spec: MetricSpec, canonical_asset: MetricAsset
) -> str:
    required_filters = (
        ", ".join(metric_spec.required_filter_concepts)
        if metric_spec.required_filter_concepts
        else "_None declared_"
    )
    source_assets = (
        ", ".join(metric_spec.source_assets)
        if metric_spec.source_assets
        else "_Derived from canonical dbt lineage_"
    )
    canonical_id = (
        metric_spec.canonical_dbt_unique_id
        or canonical_asset.dbt_unique_id
        or canonical_asset.asset_id
    )

    return "\n".join(
        [
            f"# Canonical definition: `{metric_spec.name}`",
            "",
            f"- **Owner:** {metric_spec.owner or '_Unspecified_'}",
            f"- **Canonical dbt unique_id:** `{canonical_id}`",
            f"- **Canonical asset name:** `{canonical_asset.name}`",
            f"- **Grain:** {metric_spec.grain or '_Unspecified_'}",
            f"- **Required filter concepts:** {required_filters}",
            f"- **Source assets:** {source_assets}",
            "",
            "## Canonical SQL",
            "",
            "```sql",
            canonical_asset.compiled_sql.rstrip(),
            "```",
            "",
        ]
    )


def _expected_numbers_path(config_path: Path) -> Path | None:
    candidates = [
        Path("demo") / "expected_numbers.yml",
        config_path.resolve().parent.parent / "demo" / "expected_numbers.yml",
        config_path.resolve().parent / "demo" / "expected_numbers.yml",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _load_execution_samples(
    metric_name: str,
    config_path: Path,
    assets: tuple[MetricAsset, ...],
) -> tuple[ExecutionSample, ...]:
    """Copy hand-verified demo numbers in as seed-verified execution samples.

    The live-execution layer is intentionally cut; these rows come from
    ``demo/expected_numbers.yml`` (WP-04) and are labelled as seed-verified.
    """
    expected_path = _expected_numbers_path(config_path)
    if expected_path is None:
        return ()

    try:
        data = _load_yaml_mapping(expected_path)
    except Exception as exc:
        LOGGER.warning("could not read %s: %s", expected_path, exc)
        return ()

    models = data.get("models")
    if not isinstance(models, dict):
        return ()

    assets_by_name = {asset.name: asset for asset in assets}

    samples: list[ExecutionSample] = []
    for model_name, record in models.items():
        if not isinstance(record, dict):
            continue
        if record.get("metric") != metric_name:
            continue
        asset = assets_by_name.get(str(model_name))
        if asset is None:
            continue

        numbers = record.get("numbers")
        if not isinstance(numbers, dict) or not numbers:
            continue

        grain = str(record.get("grain") or "period")
        verified_by = str(record.get("verified_by") or "seeds")
        rows = tuple(
            (str(period), value) for period, value in sorted(numbers.items())
        )
        samples.append(
            ExecutionSample(
                asset_id=asset.asset_id,
                columns=(grain, metric_name),
                rows=rows,
                delta_vs_canonical=f"seed-verified ({verified_by})",
                error=None,
            )
        )

    return tuple(samples)


# ---------------------------------------------------------------------------
# optional layers (lazy imports; leave RunResult fields None when unavailable)


def _maybe_narrate(run_result: RunResult, no_llm: bool) -> RunResult:
    try:
        from metriccourt.llm.narrator import narrate_findings
    except ImportError:
        LOGGER.info("LLM narrator layer unavailable; continuing without narration")
        return run_result

    try:
        narrated = narrate_findings(run_result, no_llm=no_llm)
    except Exception as exc:
        LOGGER.warning("narration failed: %s", exc)
        return run_result
    return narrated if isinstance(narrated, RunResult) else run_result


def _maybe_write_back(run_result: RunResult, datahub_url: str | None) -> RunResult:
    try:
        from metriccourt.datahub.writeback import DataHubWriteback
    except ImportError:
        LOGGER.info("DataHub write-back requested but the layer is not installed")
        return run_result

    try:
        try:
            writer = DataHubWriteback(datahub_url=datahub_url)
        except TypeError:
            writer = DataHubWriteback()
        ensure = getattr(writer, "ensure_structured_property_definitions", None)
        if callable(ensure):
            ensure()
        result = writer.write_verdict(
            run_result.metric_verdict, run_result.run_id, dry_run=False
        )
    except Exception as exc:
        LOGGER.warning("DataHub write-back failed: %s", exc)
        return run_result

    if isinstance(result, DataHubWritebackResult):
        return run_result.model_copy(update={"datahub_writeback": result})
    return run_result


def _maybe_run_analytics_agent(
    run_result: RunResult,
    metric_name: str,
    datahub_url: str | None,
    out_dir: Path,
    no_llm: bool,
) -> RunResult:
    try:
        from metriccourt.analytics_agent import run_analytics_agent_question
    except ImportError:
        LOGGER.info("analytics-agent requested but the layer is not installed")
        return run_result

    question = _demo_question(metric_name)
    try:
        result = run_analytics_agent_question(
            question=question,
            datahub_url=datahub_url or "http://localhost:8080",
            postgres_uri=_postgres_uri(),
            out_dir=out_dir,
            no_llm=no_llm,
        )
    except Exception as exc:
        LOGGER.warning("analytics-agent run failed: %s", exc)
        return run_result

    if isinstance(result, AgentResult):
        return run_result.model_copy(update={"analytics_agent": result})
    return run_result


def _demo_question(metric_name: str) -> str:
    questions_path = Path("demo") / "questions.yml"
    if questions_path.exists():
        try:
            data = _load_yaml_mapping(questions_path)
            entry = data.get(metric_name) or (data.get("questions") or {}).get(
                metric_name
            )
            if isinstance(entry, dict) and entry.get("question"):
                return str(entry["question"])
            if isinstance(entry, str):
                return entry
        except Exception as exc:
            LOGGER.warning("could not read %s: %s", questions_path, exc)
    return f"What was total {metric_name}?"


def _postgres_uri() -> str:
    try:
        from metriccourt.config import MetricCourtSettings

        settings = MetricCourtSettings()
        password = f":{settings.pg_password}" if settings.pg_password else ""
        return (
            f"postgresql://{settings.pg_user}{password}"
            f"@{settings.pg_host}:{settings.pg_port}/{settings.pg_db}"
        )
    except Exception:
        return "postgresql://metriccourt@localhost:5432/metriccourt"


def _maybe_render_html_report(run_result: RunResult, out_dir: Path) -> Path | None:
    try:
        from metriccourt.report.html import render_html_report
    except ImportError:
        LOGGER.info("HTML report layer unavailable; skipping index.html")
        return None

    try:
        path = render_html_report(run_result, out_dir)
    except Exception as exc:
        LOGGER.warning("HTML report rendering failed: %s", exc)
        return None

    LOGGER.info("wrote %s", path)
    return path
