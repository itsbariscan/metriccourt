"""WP-09 unit tests — P5 source-table divergence."""

from __future__ import annotations

from diff_builders import agg, context, semantics
from metriccourt.diff import p5_sources
from metriccourt.domain import ReasonCode


def test_zero_leaf_overlap_fires_with_both_sets_in_details():
    canonical = semantics(
        "model.demo.canonical",
        source_tables=("shop.staging.stg_orders",),
        leaf_sources=("source.demo.raw.orders",),
    )
    candidate = semantics(
        source_tables=("shop.staging.stg_payments",),
        leaf_sources=("source.demo.raw.payments",),
    )

    findings = p5_sources.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P5_SOURCE_DIVERGED]
    finding = findings[0]
    assert finding.details["canonical_sources"] == ["source.demo.raw.orders"]
    assert finding.details["candidate_sources"] == ["source.demo.raw.payments"]
    assert finding.confidence == "proven"  # both sets lineage-derived
    assert finding.severity == "high"


def test_shared_primary_source_with_extra_detail_table_left_to_p2():
    canonical = semantics(
        "model.demo.canonical",
        leaf_sources=("source.demo.raw.orders",),
    )
    candidate = semantics(
        leaf_sources=("source.demo.raw.orders", "source.demo.raw.order_items"),
    )

    assert p5_sources.check(canonical, candidate, context()) == []


def test_fallback_to_datahub_upstreams_then_source_tables():
    canonical = semantics(
        "model.demo.canonical",
        datahub_upstreams=("urn.dataset.orders",),
    )
    candidate = semantics(
        source_tables=("shop.staging.stg_payments",),
    )

    findings = p5_sources.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P5_SOURCE_DIVERGED]
    finding = findings[0]
    assert finding.details["canonical_resolution"] == "datahub_upstreams"
    assert finding.details["candidate_resolution"] == "source_tables"
    assert finding.confidence == "heuristic"  # parsed tables are not lineage proof


def test_primary_measure_relation_divergence_fires_heuristic():
    canonical = semantics(
        "model.demo.canonical",
        leaf_sources=("source.demo.raw.orders", "source.demo.raw.payments"),
        source_tables=("shop.stg_orders", "shop.stg_payments"),
        table_aliases={"o": "shop.stg_orders", "p": "shop.stg_payments"},
        aggregates=(
            agg("sum", expr="o.net_amount", alias="revenue"),
        ),
    )
    # Same leaf set (overlap non-zero) but the measure is summed from payments.
    candidate = semantics(
        leaf_sources=("source.demo.raw.orders", "source.demo.raw.payments"),
        source_tables=("shop.stg_orders", "shop.stg_payments"),
        table_aliases={"o": "shop.stg_orders", "p": "shop.stg_payments"},
        aggregates=(
            agg("sum", expr="p.amount", alias="revenue"),
        ),
    )

    findings = p5_sources.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P5_SOURCE_DIVERGED]
    finding = findings[0]
    assert finding.confidence == "heuristic"
    assert finding.details["canonical_measure_relation"] == "stg_orders"
    assert finding.details["candidate_measure_relation"] == "stg_payments"


def test_identical_sources_no_findings():
    canonical = semantics(
        "model.demo.canonical", leaf_sources=("source.demo.raw.orders",)
    )
    candidate = semantics(leaf_sources=("source.demo.raw.orders",))

    assert p5_sources.check(canonical, candidate, context()) == []


def test_empty_source_sets_never_guess():
    assert p5_sources.check(semantics(), semantics(), context()) == []
