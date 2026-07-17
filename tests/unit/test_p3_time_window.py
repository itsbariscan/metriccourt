"""WP-09 unit tests — P3 time-window divergence.

Includes the boundary-inclusivity case (``<`` vs ``<=``): no planted demo
model covers it, so these fixtures are its only proof.
"""

from __future__ import annotations

from diff_builders import context, pred, semantics, timefact
from metriccourt.diff import p3_time_window
from metriccourt.domain import ReasonCode


def _sem(time_fact):
    return semantics(time_dimensions=(time_fact,))


def test_time_column_differs():
    canonical = _sem(timefact("paid_at", grain="month"))
    candidate = _sem(timefact("created_at", grain="month"))

    findings = p3_time_window.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P3_TIME_COLUMN]
    finding = findings[0]
    assert finding.details == {
        "canonical_column": "paid_at",
        "candidate_column": "created_at",
    }
    assert finding.confidence == "proven"
    assert finding.severity == "high"


def test_timezone_differs():
    canonical = _sem(timefact("started_at", grain="day", timezone="utc"))
    candidate = _sem(timefact("started_at", grain="day", timezone="America/New_York"))

    findings = p3_time_window.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P3_TIMEZONE]
    finding = findings[0]
    assert finding.confidence == "proven"  # both wrappers explicit
    assert finding.details["canonical_timezone"] == "utc"
    assert finding.details["candidate_timezone"] == "America/New_York"


def test_boundary_inclusivity_differs_lt_vs_lte():
    canonical = _sem(
        timefact(
            "paid_at",
            boundary_predicates=(
                pred("paid_at >= '2024-01-01'"),
                pred("paid_at < '2024-02-01'"),
            ),
        )
    )
    candidate = _sem(
        timefact(
            "paid_at",
            boundary_predicates=(
                pred("paid_at >= '2024-01-01'"),
                pred("paid_at <= '2024-02-01'"),
            ),
        )
    )

    findings = p3_time_window.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P3_BOUNDARY]
    bounds = findings[0].details["bounds"]
    assert bounds == {
        "upper": {"canonical_inclusive": False, "candidate_inclusive": True}
    }


def test_between_counts_as_inclusive_both_bounds():
    canonical = _sem(
        timefact(
            "paid_at",
            boundary_predicates=(
                pred("paid_at >= '2024-01-01'"),
                pred("paid_at < '2024-02-01'"),
            ),
        )
    )
    candidate = _sem(
        timefact(
            "paid_at",
            boundary_predicates=(
                pred("paid_at between '2024-01-01' and '2024-02-01'"),
            ),
        )
    )

    findings = p3_time_window.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P3_BOUNDARY]
    assert "upper" in findings[0].details["bounds"]


def test_grain_differs_reports_boundary_with_grain_diff_detail():
    canonical = _sem(timefact("paid_at", grain="day"))
    candidate = _sem(timefact("paid_at", grain="month"))

    findings = p3_time_window.check(canonical, candidate, context())

    assert [f.reason_code for f in findings] == [ReasonCode.P3_BOUNDARY]
    assert findings[0].details["grain_diff"] == {
        "canonical": "day",
        "candidate": "month",
    }


def test_identical_time_facts_no_findings():
    canonical = _sem(
        timefact(
            "paid_at",
            grain="month",
            timezone="utc",
            boundary_predicates=(pred("paid_at >= '2024-01-01'"),),
        )
    )
    candidate = _sem(
        timefact(
            "paid_at",
            grain="month",
            timezone="utc",
            boundary_predicates=(pred("paid_at >= '2024-01-01'"),),
        )
    )

    assert p3_time_window.check(canonical, candidate, context()) == []


def test_no_time_dimensions_never_guesses():
    assert p3_time_window.check(semantics(), semantics(), context()) == []
    assert (
        p3_time_window.check(
            _sem(timefact("paid_at", grain="month")), semantics(), context()
        )
        == []
    )
