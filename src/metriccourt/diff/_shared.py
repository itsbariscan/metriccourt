"""Shared helpers for the deterministic diff rules.

Pure module: ``metriccourt.domain`` + ``metriccourt.diff.fragments`` + stdlib.
Every rule builds its findings through :func:`build_finding` so that
finding ids are stable hashes and line spans are attributed uniformly.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from metriccourt.diff.fragments import match_fragment_lines
from metriccourt.domain import (
    AggregateFact,
    DiffFinding,
    Pattern,
    ReasonCode,
    SqlSemantics,
)

PATTERN_BY_CODE: dict[ReasonCode, Pattern] = {
    ReasonCode.P1_FILTER_MISSING: Pattern.P1_FILTER,
    ReasonCode.P1_FILTER_EXTRA: Pattern.P1_FILTER,
    ReasonCode.P2_GRAIN_FANOUT: Pattern.P2_JOIN_GRAIN,
    ReasonCode.P3_TIME_COLUMN: Pattern.P3_TIME_WINDOW,
    ReasonCode.P3_TIMEZONE: Pattern.P3_TIME_WINDOW,
    ReasonCode.P3_BOUNDARY: Pattern.P3_TIME_WINDOW,
    ReasonCode.P4_AGG_FUNC: Pattern.P4_AGGREGATION,
    ReasonCode.P4_AGG_ARG: Pattern.P4_AGGREGATION,
    ReasonCode.P4_DISTINCTNESS: Pattern.P4_AGGREGATION,
    ReasonCode.P5_SOURCE_DIVERGED: Pattern.P5_SOURCE_TABLE,
}


def base_name(relation: str | None) -> str:
    """Lower-cased last path component of a relation / unique_id / urn."""
    if not relation:
        return ""
    return relation.rsplit(".", 1)[-1].strip().lower()


def primary_aggregate(
    semantics: SqlSemantics, metric_name: str
) -> AggregateFact | None:
    """The aggregate aliased to the metric name, else the first SELECT aggregate."""
    wanted = (metric_name or "").lower()
    if wanted:
        for aggregate in semantics.aggregates:
            if (aggregate.output_alias or "").lower() == wanted:
                return aggregate
    return semantics.aggregates[0] if semantics.aggregates else None


def aggregate_sql(aggregate: AggregateFact) -> str:
    """Reconstruct a normalized SQL fragment for an aggregate fact."""
    distinct = "DISTINCT " if aggregate.distinct else ""
    return f"{aggregate.function.upper()}({distinct}{aggregate.expression_raw_sql})"


def build_finding(
    *,
    reason_code: ReasonCode,
    key: str,
    canonical: SqlSemantics,
    candidate: SqlSemantics,
    severity: Literal["high", "medium", "low"],
    confidence: Literal["proven", "heuristic"],
    canonical_fragment: str | None,
    candidate_fragment: str | None,
    details: dict[str, Any],
    summary: str,
) -> DiffFinding:
    """Assemble a :class:`DiffFinding` with a stable id and best-effort line spans."""
    digest = hashlib.sha256(
        "|".join(
            (
                str(reason_code),
                canonical.asset.asset_id,
                candidate.asset.asset_id,
                key,
            )
        ).encode("utf-8")
    ).hexdigest()[:16]

    canonical_lines = (
        match_fragment_lines(canonical_fragment, canonical.asset.compiled_sql)
        if canonical_fragment
        else None
    )
    candidate_lines = (
        match_fragment_lines(candidate_fragment, candidate.asset.compiled_sql)
        if candidate_fragment
        else None
    )

    return DiffFinding(
        finding_id=f"{reason_code.lower()}-{digest}",
        pattern=PATTERN_BY_CODE[reason_code],
        reason_code=reason_code,
        severity=severity,
        confidence=confidence,
        canonical_asset_id=canonical.asset.asset_id,
        candidate_asset_id=candidate.asset.asset_id,
        canonical_fragment=canonical_fragment,
        candidate_fragment=candidate_fragment,
        canonical_lines=canonical_lines,
        candidate_lines=candidate_lines,
        details=details,
        deterministic_summary=summary,
    )
