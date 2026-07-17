"""WP-09 unit tests — P1 filter conjunct-set diff."""

from __future__ import annotations

from diff_builders import agg, context, pred, semantics
from metriccourt.diff import p1_filters
from metriccourt.domain import ReasonCode

CANONICAL_SQL = """select revenue_month, sum(net_amount) as revenue
from stg_orders
where is_test_order = false
  and status = 'paid'
group by revenue_month"""


def _canonical():
    return semantics(
        "model.demo.canonical",
        compiled_sql=CANONICAL_SQL,
        filters=(
            pred(
                "stg_orders.is_test_order = false",
                concept="test_account",
                raw_sql="stg_orders.is_test_order = FALSE",
            ),
            pred(
                "stg_orders.status = 'paid'",
                concept="status",
                raw_sql="stg_orders.status = 'paid'",
            ),
        ),
        aggregates=(agg("sum", expr="net_amount", alias="revenue"),),
    )


def test_missing_required_filter_is_high_severity():
    candidate = semantics(
        filters=(
            pred("stg_orders.status = 'paid'", concept="status"),
        ),
    )
    ctx = context(required_filter_concepts=("test_account",))

    findings = p1_filters.check(_canonical(), candidate, ctx)

    assert len(findings) == 1
    finding = findings[0]
    assert finding.reason_code == ReasonCode.P1_FILTER_MISSING
    assert finding.severity == "high"
    assert finding.confidence == "proven"
    assert finding.details["concept"] == "test_account"
    assert finding.canonical_fragment == "stg_orders.is_test_order = FALSE"
    assert finding.candidate_fragment is None
    assert finding.canonical_lines is not None  # predicate text is in the SQL
    assert finding.deterministic_summary


def test_missing_non_required_filter_is_medium_severity():
    candidate = semantics(
        filters=(
            pred("stg_orders.is_test_order = false", concept="test_account"),
        ),
    )
    ctx = context(required_filter_concepts=("test_account",))

    findings = p1_filters.check(_canonical(), candidate, ctx)

    assert [f.reason_code for f in findings] == [ReasonCode.P1_FILTER_MISSING]
    assert findings[0].severity == "medium"
    assert findings[0].details["concept"] == "status"


def test_extra_filter_reported_with_concept_detail():
    candidate = semantics(
        filters=(
            pred("stg_orders.is_test_order = false", concept="test_account"),
            pred("stg_orders.status = 'paid'", concept="status"),
            pred("stg_orders.region = 'emea'", concept=None),
        ),
    )

    findings = p1_filters.check(_canonical(), candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P1_FILTER_EXTRA]
    finding = findings[0]
    assert finding.severity == "medium"
    assert "concept" in finding.details and finding.details["concept"] is None
    assert finding.candidate_fragment == "stg_orders.region = 'emea'"
    assert finding.canonical_fragment is None


def test_identical_filter_sets_produce_no_findings():
    canonical = _canonical()
    candidate = semantics(filters=canonical.filters)

    assert p1_filters.check(canonical, candidate, context()) == []


def test_missing_and_extra_both_fire_and_ids_are_stable():
    candidate = semantics(
        filters=(pred("stg_orders.status in ('paid', 'refunded')", concept="status"),),
    )

    first = p1_filters.check(_canonical(), candidate, context())
    second = p1_filters.check(_canonical(), candidate, context())

    codes = sorted(f.reason_code for f in first)
    assert codes == [
        ReasonCode.P1_FILTER_EXTRA,
        ReasonCode.P1_FILTER_MISSING,
        ReasonCode.P1_FILTER_MISSING,
    ]
    assert [f.finding_id for f in first] == [f.finding_id for f in second]
    assert len({f.finding_id for f in first}) == len(first)
