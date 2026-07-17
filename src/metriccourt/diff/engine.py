"""Deterministic diff engine — compares candidate fingerprints to canonical.

Rules run in FIXED order **P5 -> P2 -> P1 -> P3 -> P4**; every firing rule is
reported (the order affects fragment attribution only, never suppression).
Unparseable SQL (either side) -> ``UNKNOWN`` with a reason; a candidate that
does not even expose the metric (no output aliased to the metric name while
the canonical has one) -> ``UNKNOWN``, never a guessed verdict. No findings ->
``CONFORMING``.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from metriccourt.analysis.semantics import TableProfile
from metriccourt.domain import (
    AssetVerdict,
    DiffFinding,
    MetricSpec,
    SqlSemantics,
    VerdictStatus,
)


class DiffContext(BaseModel):
    """Everything a rule may consult besides the two fingerprints."""

    model_config = ConfigDict(frozen=True)

    metric: MetricSpec
    table_profiles: dict[str, TableProfile] = {}
    required_filter_concepts: tuple[str, ...] = ()


# Rule modules import DiffContext for typing only; import them after the
# class definition to keep the module import-safe in any order.
from metriccourt.diff import (  # noqa: E402
    p1_filters,
    p2_join_grain,
    p3_time_window,
    p4_aggregation,
    p5_sources,
)

#: Fixed execution order — P5 first so source divergence owns fragment
#: attribution, P4 last. Never reordered, never short-circuited.
_RULES = (
    p5_sources.check,
    p2_join_grain.check,
    p1_filters.check,
    p3_time_window.check,
    p4_aggregation.check,
)


def _exposes_metric(semantics: SqlSemantics, metric_name: str) -> bool:
    wanted = (metric_name or "").lower()
    if not wanted:
        return True
    for aggregate in semantics.aggregates:
        if (aggregate.output_alias or "").lower() == wanted:
            return True
    return any(alias.lower() == wanted for alias in semantics.select_aliases)


def compare_asset_to_canonical(
    canonical: SqlSemantics,
    candidate: SqlSemantics,
    context: DiffContext,
) -> AssetVerdict:
    """Deterministically compare *candidate* against *canonical*."""
    if not canonical.parse_ok:
        return AssetVerdict(
            asset=candidate.asset,
            status=VerdictStatus.UNKNOWN,
            findings=(),
            unknown_reason=(
                "canonical SQL could not be parsed: "
                f"{canonical.parse_error or 'unknown parse failure'}"
            ),
        )

    if not candidate.parse_ok:
        return AssetVerdict(
            asset=candidate.asset,
            status=VerdictStatus.UNKNOWN,
            findings=(),
            unknown_reason=(
                "candidate SQL could not be parsed: "
                f"{candidate.parse_error or 'unknown parse failure'}"
            ),
        )

    metric_name = context.metric.name
    if _exposes_metric(canonical, metric_name) and not _exposes_metric(
        candidate, metric_name
    ):
        # The asset does not even claim to compute this metric; diffing it
        # against the canonical would be guessing (gate: canonical assets of
        # *other* metrics must never collect P-codes).
        return AssetVerdict(
            asset=candidate.asset,
            status=VerdictStatus.UNKNOWN,
            findings=(),
            unknown_reason=(
                f"candidate does not expose metric '{metric_name}': no output "
                "aliased to the metric name (canonical has one)"
            ),
        )

    findings: list[DiffFinding] = []
    for rule in _RULES:
        findings.extend(rule(canonical, candidate, context))

    return AssetVerdict(
        asset=candidate.asset,
        status=VerdictStatus.DIVERGENT if findings else VerdictStatus.CONFORMING,
        findings=tuple(findings),
        unknown_reason=None,
    )
