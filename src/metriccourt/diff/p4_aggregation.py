"""P4 — aggregation divergence.

Primary aggregate = the one whose ``output_alias`` matches the metric name,
else the first SELECT aggregate. Function differs -> ``P4_AGG_FUNC`` (argument
comparison skipped as implied). Same function: normalized argument differs ->
``P4_AGG_ARG``; distinct flag differs -> ``P4_DISTINCTNESS``. Aggregate-FILTER
clause diffs fold into the ``P4_AGG_ARG`` finding's details (emitting one when
the argument itself is unchanged).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from metriccourt.diff._shared import aggregate_sql, build_finding, primary_aggregate
from metriccourt.domain import AggregateFact, DiffFinding, ReasonCode, SqlSemantics

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a runtime cycle
    from metriccourt.diff.engine import DiffContext


def _filter_diff(
    canonical_aggregate: AggregateFact, candidate_aggregate: AggregateFact
) -> dict[str, list[str]] | None:
    canonical_keys = {fact.key for fact in canonical_aggregate.filter_predicates}
    candidate_keys = {fact.key for fact in candidate_aggregate.filter_predicates}
    if canonical_keys == candidate_keys:
        return None
    return {
        "canonical_only": sorted(canonical_keys - candidate_keys),
        "candidate_only": sorted(candidate_keys - canonical_keys),
    }


def check(
    canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext
) -> list[DiffFinding]:
    canonical_aggregate = primary_aggregate(canonical, context.metric.name)
    candidate_aggregate = primary_aggregate(candidate, context.metric.name)
    if canonical_aggregate is None or candidate_aggregate is None:
        return []  # nothing provable — never guess

    canonical_fragment = aggregate_sql(canonical_aggregate)
    candidate_fragment = aggregate_sql(candidate_aggregate)
    base_details: dict[str, Any] = {
        "canonical_aggregate": canonical_aggregate.key,
        "candidate_aggregate": candidate_aggregate.key,
    }

    if canonical_aggregate.function != candidate_aggregate.function:
        return [
            build_finding(
                reason_code=ReasonCode.P4_AGG_FUNC,
                key=(
                    f"func:{canonical_aggregate.function}"
                    f"|{candidate_aggregate.function}"
                ),
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence="proven",
                canonical_fragment=canonical_fragment,
                candidate_fragment=candidate_fragment,
                details={
                    **base_details,
                    "canonical_function": canonical_aggregate.function,
                    "candidate_function": candidate_aggregate.function,
                },
                summary=(
                    f"Aggregate function differs: canonical "
                    f"{canonical_fragment} vs candidate {candidate_fragment}."
                ),
            )
        ]

    findings: list[DiffFinding] = []
    filter_diff = _filter_diff(canonical_aggregate, candidate_aggregate)

    if (
        canonical_aggregate.expression_key != candidate_aggregate.expression_key
        or filter_diff is not None
    ):
        details = {
            **base_details,
            "canonical_expression": canonical_aggregate.expression_key,
            "candidate_expression": candidate_aggregate.expression_key,
        }
        if filter_diff is not None:
            details["aggregate_filter_diff"] = filter_diff
        if canonical_aggregate.expression_key != candidate_aggregate.expression_key:
            summary = (
                f"Aggregate argument differs: canonical {canonical_fragment} "
                f"vs candidate {candidate_fragment}."
            )
        else:
            summary = (
                f"Aggregate FILTER clause differs on {canonical_fragment} "
                "(see aggregate_filter_diff)."
            )
        findings.append(
            build_finding(
                reason_code=ReasonCode.P4_AGG_ARG,
                key=(
                    f"arg:{canonical_aggregate.expression_key}"
                    f"|{candidate_aggregate.expression_key}"
                ),
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence="proven",
                canonical_fragment=canonical_fragment,
                candidate_fragment=candidate_fragment,
                details=details,
                summary=summary,
            )
        )

    if canonical_aggregate.distinct != candidate_aggregate.distinct:
        findings.append(
            build_finding(
                reason_code=ReasonCode.P4_DISTINCTNESS,
                key=(
                    f"distinct:{canonical_aggregate.distinct}"
                    f"|{candidate_aggregate.distinct}"
                ),
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence="proven",
                canonical_fragment=canonical_fragment,
                candidate_fragment=candidate_fragment,
                details={
                    **base_details,
                    "canonical_distinct": canonical_aggregate.distinct,
                    "candidate_distinct": candidate_aggregate.distinct,
                },
                summary=(
                    "Aggregate distinctness differs: canonical "
                    f"{canonical_fragment} vs candidate {candidate_fragment}."
                ),
            )
        )

    return findings
