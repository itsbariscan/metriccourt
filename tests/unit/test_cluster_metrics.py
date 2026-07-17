"""WP-17: unit tests for the metric-divergence clustering harness.

Exercises the pure helpers plus one end-to-end triage over synthetic parallel
"sibling" models — one of which carries a minority scan-scope filter — to prove
the harness isolates that filter and ignores the predicate every sibling shares.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_harness():
    src = REPO_ROOT / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    spec = importlib.util.spec_from_file_location(
        "cluster_metrics", REPO_ROOT / "scripts" / "cluster_metrics.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("cluster_metrics", module)  # dataclass annotation resolution
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cm():
    return _load_harness()


@pytest.fixture(scope="module")
def domain():
    src = REPO_ROOT / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    import metriccourt.domain as d

    return d


def _asset(domain, name: str, sql: str, upstreams: list[str]):
    return domain.MetricAsset(
        asset_id=f"model.x.{name}",
        name=name,
        datahub_urn=None,
        dbt_unique_id=f"model.x.{name}",
        sql_path=None,
        compiled_sql=sql,
        dialect="snowflake",
        lineage=domain.LineageInfo(direct_upstreams=tuple(upstreams)),
    )


_BASE_SQL = "SELECT id, amount FROM analytics.orders WHERE region = 'us'"
_OUTLIER_SQL = (
    "SELECT id, amount FROM analytics.orders WHERE region = 'us' "
    "AND created_year >= 2020"
)


def test_metric_tokens_matches_business_tokens(cm):
    assert cm.metric_tokens("rpt_revenue_events_stage_verify") == {"revenue"}
    assert cm.metric_tokens("dim_date") == set()
    assert "mrr" in cm.metric_tokens("fct_mrr")


def test_is_scan_scope_predicate_positive(cm):
    assert cm.is_scan_scope_predicate("PAGE_VIEW_START >= '2019-01-01'")
    assert cm.is_scan_scope_predicate("APP_ID = 'gitlab'")
    assert cm.is_scan_scope_predicate("ORDERS.CREATED_YEAR >= 2020")
    assert cm.is_scan_scope_predicate("IS_DELETED = FALSE")


def test_is_scan_scope_predicate_negative(cm):
    # Function-wrapped content filter — not a scan-scope predicate.
    assert not cm.is_scan_scope_predicate("REGEXP_LIKE(PAGE_URL_PATH, '/pipelines')")
    # Incremental self-MAX subquery — not a scan-scope predicate.
    assert not cm.is_scan_scope_predicate("PAGE_VIEW_START >= (SELECT MAX(d) FROM t)")


def test_cluster_groups_parallel_siblings(cm, domain):
    names = [
        "rpt_revenue_events_stage_verify",
        "rpt_revenue_events_stage_create",
        "rpt_revenue_events_stage_plan",
    ]
    assets = [_asset(domain, n, _BASE_SQL, ["model.x.orders"]) for n in names]
    clusters = cm.cluster_assets(assets, min_size=2)
    assert len(clusters) == 1
    assert clusters[0].token == "revenue"
    assert {m.name for m in clusters[0].members} == set(names)


def test_unrelated_models_do_not_cluster(cm, domain):
    # Same token is not enough — no shared upstream lineage.
    a = _asset(domain, "rpt_revenue_daily", _BASE_SQL, ["model.x.orders"])
    b = _asset(domain, "rpt_revenue_weekly", _BASE_SQL, ["model.x.sessions"])
    assert cm.cluster_assets([a, b], min_size=2) == []


def test_pick_canonical_returns_a_member(cm, domain):
    names = [
        "rpt_revenue_events_stage_verify",
        "rpt_revenue_events_stage_create",
        "rpt_revenue_events_stage_plan",
    ]
    assets = [_asset(domain, n, _BASE_SQL, ["model.x.orders"]) for n in names]
    cluster = cm.cluster_assets(assets, min_size=2)[0]
    canonical = cm.pick_canonical(cluster)
    assert canonical in cluster.members


def test_triage_surfaces_minority_scan_scope_filter(cm, domain):
    # Two siblings scan the full source; one floors on created_year. The floor
    # is the honest signal; the shared region filter must never surface.
    assets = [
        _asset(domain, "rpt_revenue_events_stage_verify", _BASE_SQL, ["model.x.orders"]),
        _asset(domain, "rpt_revenue_events_stage_create", _BASE_SQL, ["model.x.orders"]),
        _asset(domain, "rpt_revenue_events_stage_plan", _OUTLIER_SQL, ["model.x.orders"]),
    ]
    cluster = cm.cluster_assets(assets, min_size=2)[0]
    findings = cm.triage_scan_scope(cluster, {})

    assert findings, "expected the minority created_year floor to surface"
    fragments = {f.fragment for f in findings}
    assert any("CREATED_YEAR" in frag.upper() for frag in fragments)
    # The predicate every sibling shares is not a divergence.
    assert all("REGION" not in frag.upper() for frag in fragments)
    # It is genuinely a minority (1 of 3 members carries it).
    assert all(f.minority_count == 1 and f.cluster_size == 3 for f in findings)


def test_no_findings_when_all_siblings_identical(cm, domain):
    assets = [
        _asset(domain, "rpt_revenue_events_stage_verify", _BASE_SQL, ["model.x.orders"]),
        _asset(domain, "rpt_revenue_events_stage_create", _BASE_SQL, ["model.x.orders"]),
        _asset(domain, "rpt_revenue_events_stage_plan", _BASE_SQL, ["model.x.orders"]),
    ]
    cluster = cm.cluster_assets(assets, min_size=2)[0]
    assert cm.triage_scan_scope(cluster, {}) == []
