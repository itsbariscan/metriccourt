"""WP-09 unit tests — P2 join-grain fan-out (incl. grain-restoration negatives)."""

from __future__ import annotations

from diff_builders import agg, context, join, semantics
from metriccourt.analysis.semantics import TableProfile
from metriccourt.diff import p2_join_grain
from metriccourt.domain import ReasonCode

FANOUT_JOIN = join(
    "shop.stg_order_items",
    left_ref="shop.stg_orders",
    condition_keys=("orders.order_id = order_items.order_id",),
    cardinality="fanout_risk",
)


def _canonical():
    return semantics(
        "model.demo.canonical",
        aggregates=(agg("sum", expr="net_amount", alias="revenue"),),
        group_by_keys=("revenue_month",),
    )


def _candidate(**overrides):
    defaults = dict(
        joins=(FANOUT_JOIN,),
        aggregates=(agg("sum", expr="net_amount", alias="revenue"),),
        group_by_keys=("revenue_month",),
    )
    defaults.update(overrides)
    return semantics("model.demo.candidate", **defaults)


def test_fanout_join_with_vulnerable_sum_fires_heuristic():
    findings = p2_join_grain.check(_canonical(), _candidate(), context())

    assert [f.reason_code for f in findings] == [ReasonCode.P2_GRAIN_FANOUT]
    finding = findings[0]
    assert finding.confidence == "heuristic"  # naming-based cardinality only
    assert finding.severity == "high"
    assert finding.details["right_relation"] == "shop.stg_order_items"
    assert finding.candidate_fragment == FANOUT_JOIN.raw_sql
    assert finding.deterministic_summary


def test_dbt_unique_test_profile_upgrades_confidence_to_proven():
    profiles = {
        "shop.stg_order_items": TableProfile(
            relation="shop.stg_order_items",
            unique_keys=(("order_item_id",),),  # join is on order_id, not the PK
            source="dbt_tests",
        )
    }

    findings = p2_join_grain.check(
        _canonical(), _candidate(), context(table_profiles=profiles)
    )

    assert [f.reason_code for f in findings] == [ReasonCode.P2_GRAIN_FANOUT]
    assert findings[0].confidence == "proven"


def test_count_star_and_plain_count_are_vulnerable():
    candidate = _candidate(aggregates=(agg("count", expr="*", alias="revenue"),))

    findings = p2_join_grain.check(_canonical(), candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P2_GRAIN_FANOUT]


def test_distinct_count_restores_grain_no_finding():
    candidate = _candidate(
        aggregates=(agg("count", distinct=True, expr="order_id", alias="revenue"),)
    )

    assert p2_join_grain.check(_canonical(), candidate, context()) == []


def test_group_by_join_key_restores_grain_no_finding():
    candidate = _candidate(group_by_keys=("revenue_month", "orders.order_id"))

    assert p2_join_grain.check(_canonical(), candidate, context()) == []


def test_same_fanout_join_in_canonical_no_finding():
    canonical = semantics(
        "model.demo.canonical",
        joins=(FANOUT_JOIN,),
        aggregates=(agg("sum", expr="net_amount", alias="revenue"),),
    )

    assert p2_join_grain.check(canonical, _candidate(), context()) == []


def test_many_to_one_join_no_finding():
    candidate = _candidate(
        joins=(
            join(
                "shop.stg_users",
                condition_keys=("sessions.user_id = users.user_id",),
                cardinality="many_to_one",
            ),
        )
    )

    assert p2_join_grain.check(_canonical(), candidate, context()) == []
