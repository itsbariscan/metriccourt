"""WP-09 unit tests — P4 aggregation divergence."""

from __future__ import annotations

from diff_builders import agg, context, pred, semantics
from metriccourt.diff import p4_aggregation
from metriccourt.domain import ReasonCode


def _sem(*aggregates):
    return semantics(aggregates=tuple(aggregates))


def test_function_differs():
    canonical = _sem(agg("sum", expr="net_amount", alias="revenue"))
    candidate = _sem(agg("avg", expr="net_amount", alias="revenue"))

    findings = p4_aggregation.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P4_AGG_FUNC]
    finding = findings[0]
    assert finding.details["canonical_function"] == "sum"
    assert finding.details["candidate_function"] == "avg"
    assert finding.canonical_fragment == "SUM(net_amount)"
    assert finding.candidate_fragment == "AVG(net_amount)"


def test_argument_differs():
    canonical = _sem(agg("sum", expr="net_amount", alias="revenue"))
    candidate = _sem(agg("sum", expr="gross_amount", alias="revenue"))

    findings = p4_aggregation.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P4_AGG_ARG]
    assert findings[0].details["canonical_expression"] == "net_amount"
    assert findings[0].details["candidate_expression"] == "gross_amount"


def test_distinctness_differs():
    canonical = _sem(agg("count", distinct=True, expr="user_id", alias="active_users"))
    candidate = _sem(agg("count", distinct=False, expr="user_id", alias="active_users"))

    findings = p4_aggregation.check(
        canonical, candidate, context(metric_name="active_users")
    )

    assert [f.reason_code for f in findings] == [ReasonCode.P4_DISTINCTNESS]
    assert findings[0].details["canonical_distinct"] is True
    assert findings[0].details["candidate_distinct"] is False


def test_distinctness_and_argument_both_fire():
    canonical = _sem(agg("count", distinct=True, expr="user_id", alias="active_users"))
    candidate = _sem(
        agg("count", distinct=False, expr="session_id", alias="active_users")
    )

    findings = p4_aggregation.check(
        canonical, candidate, context(metric_name="active_users")
    )

    assert sorted(f.reason_code for f in findings) == [
        ReasonCode.P4_AGG_ARG,
        ReasonCode.P4_DISTINCTNESS,
    ]


def test_aggregate_filter_diff_folds_into_agg_arg_details():
    canonical = _sem(
        agg(
            "sum",
            expr="net_amount",
            alias="revenue",
            filter_predicates=(
                pred("status = 'paid'", concept="status", clause="aggregate_filter"),
            ),
        )
    )
    candidate = _sem(agg("sum", expr="net_amount", alias="revenue"))

    findings = p4_aggregation.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P4_AGG_ARG]
    assert findings[0].details["aggregate_filter_diff"] == {
        "canonical_only": ["status = 'paid'"],
        "candidate_only": [],
    }


def test_primary_aggregate_selected_by_metric_alias():
    canonical = _sem(agg("sum", expr="net_amount", alias="revenue"))
    candidate = _sem(
        agg("count", expr="order_id", alias="order_count"),
        agg("sum", expr="net_amount", alias="revenue"),
    )

    assert p4_aggregation.check(canonical, candidate, context()) == []


def test_fallback_to_first_aggregate_when_no_alias_matches():
    canonical = _sem(agg("sum", expr="net_amount", alias="total"))
    candidate = _sem(agg("max", expr="net_amount", alias="total"))

    findings = p4_aggregation.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P4_AGG_FUNC]


def test_missing_aggregates_never_guess():
    assert p4_aggregation.check(_sem(), _sem(agg("sum")), context()) == []
    assert p4_aggregation.check(_sem(agg("sum")), _sem(), context()) == []
