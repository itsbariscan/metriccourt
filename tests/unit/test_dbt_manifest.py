from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from metriccourt.sources.dbt_manifest import build_schema_dict, load_assets

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "manifests"


def test_toy_manifest_yields_twelve_marts_with_correct_lineage() -> None:
    manifest_path = FIXTURE_DIR / "toy_manifest.json"
    manifest = _read_manifest(manifest_path)

    assets = load_assets(manifest_path, dialect="postgres")
    asset_by_id = {asset.asset_id: asset for asset in assets}

    model_ids = _model_ids(manifest)
    assert set(asset_by_id) == model_ids

    mart_ids = {
        unique_id
        for unique_id in model_ids
        if _node_is_mart(_as_mapping(manifest["nodes"][unique_id]))
    }
    assert len(mart_ids) == 12

    for unique_id in model_ids:
        asset = asset_by_id[unique_id]
        assert asset.dbt_unique_id == unique_id
        assert asset.asset_id == unique_id
        assert asset.datahub_urn is None
        assert asset.dialect == "postgres"
        assert isinstance(asset.compiled_sql, str)

        assert asset.lineage.direct_upstreams == _direct_parent_ids(manifest, unique_id)
        assert set(asset.lineage.leaf_sources) == set(
            _expected_leaf_sources(manifest, unique_id)
        )

    # Spot-check leaf_sources recursion through intermediate models.
    revenue = asset_by_id["model.toy.mart_revenue"]
    assert set(revenue.lineage.leaf_sources) == {
        "source.toy.raw.orders",
        "source.toy.raw.payments",
    }
    country = asset_by_id["model.toy.mart_country_revenue"]
    assert set(country.lineage.leaf_sources) == {
        "source.toy.raw.orders",
        "source.toy.raw.payments",
        "source.toy.raw.customers",
        "seed.toy.country_codes",
    }

    # Every mart has non-empty leaf sources.
    for unique_id in mart_ids:
        assert asset_by_id[unique_id].lineage.leaf_sources


def test_toy_manifest_raw_code_renderer_resolves_trivial_jinja() -> None:
    manifest_path = FIXTURE_DIR / "toy_manifest.json"

    assets = {asset.name: asset for asset in load_assets(manifest_path, dialect="postgres")}

    # mart_mrr has no compiled_code: raw_code jinja must be resolved.
    mrr = assets["mart_mrr"]
    assert mrr.compiled_sql
    assert "{{" not in mrr.compiled_sql
    assert "{%" not in mrr.compiled_sql
    assert "config(" not in mrr.compiled_sql
    assert '"warehouse"."analytics"."stg_payments"' in mrr.compiled_sql
    assert "amount >= 0" in mrr.compiled_sql
    assert "metriccourt_unrenderable" not in mrr.meta

    # meta is carried through verbatim (node meta + config meta).
    assert mrr.meta["layer"] == "marts"
    assert mrr.meta["owner"] == "analytics"


def test_toy_manifest_build_schema_dict_uses_relation_names_and_columns() -> None:
    manifest_path = FIXTURE_DIR / "toy_manifest.json"
    manifest = _read_manifest(manifest_path)

    schema = build_schema_dict(manifest_path)
    assert isinstance(schema, dict)

    expected_relations_with_columns: set[str] = set()
    for collection_name in ("nodes", "sources"):
        for value in _as_mapping(manifest.get(collection_name)).values():
            obj = _as_mapping(value)
            relation_name = obj.get("relation_name")
            columns = obj.get("columns")
            if relation_name and columns:
                expected_relations_with_columns.add(str(relation_name))

    assert expected_relations_with_columns
    assert expected_relations_with_columns.issubset(set(schema))

    for relation_name in expected_relations_with_columns:
        assert schema[relation_name]
        assert all(isinstance(column, str) for column in schema[relation_name])
        assert all(isinstance(dtype, str) for dtype in schema[relation_name].values())

    assert schema['"warehouse"."raw"."orders"']["order_id"] == "integer"
    assert schema['"warehouse"."analytics"."stg_payments"']["amount"] == "numeric"


def test_gitlab_snippet_loads_without_raising() -> None:
    manifest_path = FIXTURE_DIR / "gitlab_snippet.json"
    manifest = _read_manifest(manifest_path)

    assets = load_assets(manifest_path, dialect="snowflake")
    assert isinstance(assets, list)
    assert len(assets) == len(_model_ids(manifest))

    asset_by_name = {asset.name: asset for asset in assets}

    for asset in assets:
        assert asset.asset_id
        assert asset.dbt_unique_id == asset.asset_id
        assert isinstance(asset.compiled_sql, str)

    # prep_date has non-trivial jinja macros: flagged, not raised.
    prep_date = asset_by_name["prep_date"]
    assert prep_date.compiled_sql == ""
    assert prep_date.meta["metriccourt_unrenderable"] is True

    # dim_date has compiled_code: taken as-is.
    assert "PREP_DATE" in asset_by_name["dim_date"].compiled_sql

    # fct_mrr has only raw_code with a resolvable ref.
    assert "PROD.COMMON.DIM_DATE" in asset_by_name["fct_mrr"].compiled_sql

    schema = build_schema_dict(manifest_path)
    assert isinstance(schema, dict)
    assert schema["RAW.DATE.DATE_DETAILS"]["date_day"] == "date"


def test_raw_code_renderer_resolves_trivial_dbt_jinja(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest = {
        "metadata": {
            "project_name": "demo",
            "vars": {
                "threshold": 7,
            },
        },
        "nodes": {
            "model.demo.stg_orders": {
                "unique_id": "model.demo.stg_orders",
                "resource_type": "model",
                "package_name": "demo",
                "name": "stg_orders",
                "relation_name": "analytics.stg_orders",
                "original_file_path": "models/staging/stg_orders.sql",
                "raw_code": "select order_id from {{ source('raw', 'orders') }}",
                "depends_on": {
                    "nodes": ["source.demo.raw.orders"],
                },
                "columns": {
                    "order_id": {
                        "name": "order_id",
                        "data_type": "integer",
                    },
                },
                "meta": {
                    "layer": "staging",
                },
            },
            "model.demo.mart_orders": {
                "unique_id": "model.demo.mart_orders",
                "resource_type": "model",
                "package_name": "demo",
                "name": "mart_orders",
                "relation_name": "analytics.mart_orders",
                "original_file_path": "models/marts/mart_orders.sql",
                "raw_code": (
                    "{{ config(materialized='table') }}\n"
                    "select {{ var('threshold') }} as threshold "
                    "from {{ ref('stg_orders') }}"
                ),
                "depends_on": {
                    "nodes": ["model.demo.stg_orders"],
                },
                "columns": {
                    "threshold": {
                        "name": "threshold",
                        "data_type": "integer",
                    },
                },
            },
        },
        "sources": {
            "source.demo.raw.orders": {
                "unique_id": "source.demo.raw.orders",
                "resource_type": "source",
                "package_name": "demo",
                "source_name": "raw",
                "name": "orders",
                "relation_name": "raw.orders",
                "columns": {
                    "order_id": {
                        "name": "order_id",
                        "data_type": "integer",
                    },
                },
            },
        },
        "parent_map": {
            "model.demo.stg_orders": ["source.demo.raw.orders"],
            "model.demo.mart_orders": ["model.demo.stg_orders"],
        },
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assets = {asset.name: asset for asset in load_assets(manifest_path, dialect="postgres")}

    assert assets["stg_orders"].compiled_sql == "select order_id from raw.orders"
    assert assets["stg_orders"].lineage.leaf_sources == ("source.demo.raw.orders",)
    assert assets["stg_orders"].meta["layer"] == "staging"

    assert "{{" not in assets["mart_orders"].compiled_sql
    assert "{%" not in assets["mart_orders"].compiled_sql
    assert "config(" not in assets["mart_orders"].compiled_sql
    assert "7 as threshold" in assets["mart_orders"].compiled_sql
    assert "analytics.stg_orders" in assets["mart_orders"].compiled_sql
    assert assets["mart_orders"].lineage.direct_upstreams == ("model.demo.stg_orders",)
    assert assets["mart_orders"].lineage.leaf_sources == ("source.demo.raw.orders",)

    schema = build_schema_dict(manifest_path)
    assert schema["raw.orders"]["order_id"] == "integer"
    assert schema["analytics.stg_orders"]["order_id"] == "integer"
    assert schema["analytics.mart_orders"]["threshold"] == "integer"


def test_unrenderable_jinja_yields_empty_sql_and_flag(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest = {
        "metadata": {
            "project_name": "demo",
            "vars": {},
        },
        "nodes": {
            "model.demo.bad_model": {
                "unique_id": "model.demo.bad_model",
                "resource_type": "model",
                "package_name": "demo",
                "name": "bad_model",
                "relation_name": "analytics.bad_model",
                "original_file_path": "models/marts/bad_model.sql",
                "raw_code": "select {{ custom_macro('x') }} as value",
                "meta": {
                    "owner": "analytics",
                },
            },
        },
        "sources": {},
        "parent_map": {
            "model.demo.bad_model": [],
        },
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assets = load_assets(manifest_path, dialect="postgres")

    assert len(assets) == 1
    assert assets[0].compiled_sql == ""
    assert assets[0].meta["owner"] == "analytics"
    assert assets[0].meta["metriccourt_unrenderable"] is True


def _read_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _model_ids(manifest: Mapping[str, Any]) -> set[str]:
    return {
        str(unique_id)
        for unique_id, value in _as_mapping(manifest.get("nodes")).items()
        if _is_model_node(str(unique_id), _as_mapping(value))
    }


def _is_model_node(unique_id: str, node: Mapping[str, Any]) -> bool:
    resource_type = node.get("resource_type")
    if resource_type is not None:
        return str(resource_type).lower() == "model"
    return unique_id.startswith("model.")


def _node_is_mart(node: Mapping[str, Any]) -> bool:
    fqn_value = node.get("fqn")
    fqn_parts = (
        {str(part).lower() for part in fqn_value}
        if isinstance(fqn_value, list)
        else set()
    )

    raw_path = str(node.get("original_file_path") or node.get("path") or "")
    path = raw_path.replace("\\", "/").lower()
    padded_path = f"/{path}/"

    return "marts" in fqn_parts or "/marts/" in padded_path


def _direct_parent_ids(manifest: Mapping[str, Any], unique_id: str) -> tuple[str, ...]:
    parent_map = _as_mapping(manifest.get("parent_map"))

    if unique_id in parent_map:
        return _tuple_of_str(parent_map.get(unique_id))

    node = _as_mapping(_as_mapping(manifest.get("nodes")).get(unique_id))
    depends_on = _as_mapping(node.get("depends_on"))
    return _tuple_of_str(depends_on.get("nodes"))


def _expected_leaf_sources(
    manifest: Mapping[str, Any],
    unique_id: str,
) -> tuple[str, ...]:
    leaves: list[str] = []
    visited: set[str] = set()

    def walk(current_uid: str) -> None:
        for parent_uid in _direct_parent_ids(manifest, current_uid):
            if parent_uid in visited:
                continue
            visited.add(parent_uid)

            if _is_source_or_seed(manifest, parent_uid):
                if parent_uid not in leaves:
                    leaves.append(parent_uid)
                continue

            walk(parent_uid)

    walk(unique_id)
    return tuple(leaves)


def _is_source_or_seed(manifest: Mapping[str, Any], unique_id: str) -> bool:
    if unique_id.startswith("source.") or unique_id.startswith("seed."):
        return True

    if unique_id in _as_mapping(manifest.get("sources")):
        return True

    node = _as_mapping(_as_mapping(manifest.get("nodes")).get(unique_id))
    return str(node.get("resource_type") or "").lower() == "seed"


def _tuple_of_str(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value if item is not None)
    return ()


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}
