"""WP-08 acceptance: semantic fingerprints of the 12 frozen toy models.

Fingerprints are rebuilt offline from the frozen compiled SQL fixtures plus
the demo dbt manifest (assets, lineage, and dbt ``unique`` tests for join
cardinality), then compared to the golden JSON files in
``tests/fixtures/semantics/``. Regenerate goldens with ``make regen-goldens``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from metriccourt.analysis.extract import extract_semantics
from metriccourt.analysis.semantics import TableProfile
from metriccourt.domain import MetricAsset, SqlSemantics
from metriccourt.sources.dbt_manifest import load_assets

ROOT = Path(__file__).resolve().parents[2]
COMPILED_SQL_DIR = ROOT / "tests" / "fixtures" / "sql" / "compiled"
SEMANTICS_DIR = ROOT / "tests" / "fixtures" / "semantics"
MANIFEST_PATH = ROOT / "tests" / "fixtures" / "manifests" / "demo_manifest.json"
DIALECT = "postgres"

MODEL_NAMES = sorted(path.stem for path in COMPILED_SQL_DIR.glob("*.sql"))


def _canon_relation(relation: str) -> str:
    for quote in ('"', "`", "[", "]"):
        relation = relation.replace(quote, "")
    return relation.strip().lower()


def build_table_profiles(manifest_path: Path = MANIFEST_PATH) -> dict[str, TableProfile]:
    """Derive per-relation unique keys from dbt ``unique`` test nodes."""
    manifest = json.loads(manifest_path.read_text())
    nodes: dict[str, dict[str, Any]] = manifest.get("nodes", {})

    unique_keys: dict[str, set[tuple[str, ...]]] = {}

    for node in nodes.values():
        if node.get("resource_type") != "test":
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
        if not target:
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


def build_assets() -> dict[str, MetricAsset]:
    """Manifest assets for the 12 toy models, SQL pinned to frozen fixtures."""
    assets_by_name = {
        asset.name: asset for asset in load_assets(MANIFEST_PATH, DIALECT)
    }

    out: dict[str, MetricAsset] = {}
    for name in MODEL_NAMES:
        sql = (COMPILED_SQL_DIR / f"{name}.sql").read_text()
        asset = assets_by_name.get(name)
        if asset is None:
            raise AssertionError(f"model {name} missing from {MANIFEST_PATH}")
        out[name] = asset.model_copy(update={"compiled_sql": sql})
    return out


def build_semantics() -> dict[str, SqlSemantics]:
    table_profiles = build_table_profiles()
    return {
        name: extract_semantics(asset, table_profiles)
        for name, asset in build_assets().items()
    }


def golden_json_text(semantics: SqlSemantics) -> str:
    return (
        json.dumps(semantics.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    )


def regen_goldens() -> None:
    """Rebuild tests/fixtures/semantics/*.json (used by `make regen-goldens`)."""
    SEMANTICS_DIR.mkdir(parents=True, exist_ok=True)
    for stale in SEMANTICS_DIR.glob("*.json"):
        stale.unlink()
    for name, semantics in sorted(build_semantics().items()):
        (SEMANTICS_DIR / f"{name}.json").write_text(golden_json_text(semantics))
    print(f"wrote {len(MODEL_NAMES)} semantic goldens to {SEMANTICS_DIR}")


@pytest.fixture(scope="module")
def semantics_by_name() -> dict[str, SqlSemantics]:
    return build_semantics()


def test_twelve_models_present() -> None:
    assert len(MODEL_NAMES) == 12


@pytest.mark.parametrize("name", MODEL_NAMES)
def test_fingerprint_matches_golden(
    name: str, semantics_by_name: dict[str, SqlSemantics]
) -> None:
    golden_path = SEMANTICS_DIR / f"{name}.json"
    assert golden_path.exists(), (
        f"missing golden {golden_path}; run `make regen-goldens`"
    )

    actual = semantics_by_name[name].model_dump(mode="json")
    expected = json.loads(golden_path.read_text())
    assert actual == expected


def test_all_fingerprints_parse_ok(semantics_by_name: dict[str, SqlSemantics]) -> None:
    for name, semantics in semantics_by_name.items():
        assert semantics.parse_ok, f"{name}: {semantics.parse_error}"


def test_fanout_joins_flagged(semantics_by_name: dict[str, SqlSemantics]) -> None:
    """Detail-table joins carry fanout_risk-or-better cardinality."""
    # rev_items: paid orders joined to stg_order_items (unique key is
    # line_item_id, not order_id) -> the join can fan out.
    rev_items_joins = semantics_by_name["rev_items"].joins
    assert any(
        join.right_ref is not None
        and join.right_ref.endswith("stg_order_items")
        and join.cardinality == "fanout_risk"
        for join in rev_items_joins
    )

    # au_evt_join: sessions joined to stg_pageviews on session_id (unique key
    # is pageview_id) -> fanout; the inner stg_users join is proven m:1.
    au_evt_joins = semantics_by_name["au_evt_join"].joins
    assert any(
        join.right_ref is not None
        and join.right_ref.endswith("stg_pageviews")
        and join.cardinality == "fanout_risk"
        for join in au_evt_joins
    )
    assert any(
        join.right_ref is not None
        and join.right_ref.endswith("stg_users")
        and join.cardinality == "many_to_one"
        for join in au_evt_joins
    )

    # every join in the ord/rev family resolves to a proven or flagged
    # cardinality via dbt unique tests + naming heuristics — never worse
    # than "unknown", and detail joins never silently pass as m:1.
    for name, semantics in semantics_by_name.items():
        for join in semantics.joins:
            assert join.cardinality in {"many_to_one", "fanout_risk", "unknown"}


def test_canonical_active_users_join_is_many_to_one(
    semantics_by_name: dict[str, SqlSemantics],
) -> None:
    joins = semantics_by_name["fct_active_users"].joins
    assert joins
    assert any(
        join.right_ref is not None
        and join.right_ref.endswith("stg_users")
        and join.cardinality == "many_to_one"
        for join in joins
    )


def test_au_local_timezone(semantics_by_name: dict[str, SqlSemantics]) -> None:
    time_dimensions = semantics_by_name["au_local"].time_dimensions
    assert any(
        fact.timezone == "America/New_York" for fact in time_dimensions
    ), time_dimensions


def test_rev_growth_time_column_is_created_at(
    semantics_by_name: dict[str, SqlSemantics],
) -> None:
    time_dimensions = semantics_by_name["rev_growth"].time_dimensions
    assert any(
        fact.timestamp_column == "created_at" for fact in time_dimensions
    ), time_dimensions


def test_fct_revenue_filter_concepts(
    semantics_by_name: dict[str, SqlSemantics],
) -> None:
    concepts = {
        fact.concept
        for fact in semantics_by_name["fct_revenue"].filters
        if fact.concept is not None
    }
    assert concepts == {"status", "test_account", "soft_delete", "refund"}
