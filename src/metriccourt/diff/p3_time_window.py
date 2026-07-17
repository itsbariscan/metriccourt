"""P3 — time-window divergence.

Aligns the primary :class:`TimeFact` of each fingerprint (same-column match
first, positional fallback) and compares:

- timestamp column differs      -> ``P3_TIME_COLUMN`` (further checks skipped:
  timezone/boundary diffs on different columns are noise)
- timezone wrapper differs      -> ``P3_TIMEZONE``
- truncation grain differs      -> ``P3_BOUNDARY`` with ``details["grain_diff"]``
- boundary inclusivity differs  -> ``P3_BOUNDARY`` (``<`` vs ``<=``, BETWEEN)
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from metriccourt.diff._shared import build_finding
from metriccourt.domain import DiffFinding, ReasonCode, SqlSemantics, TimeFact

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a runtime cycle
    from metriccourt.diff.engine import DiffContext

_OP_RE = re.compile(r"(<=|>=|<|>)")


def _primary_time(semantics: SqlSemantics) -> TimeFact | None:
    return semantics.time_dimensions[0] if semantics.time_dimensions else None


def _matching_time(semantics: SqlSemantics, column: str) -> TimeFact | None:
    for fact in semantics.time_dimensions:
        if fact.timestamp_column == column:
            return fact
    return _primary_time(semantics)


def _boundary_signature(fact: TimeFact) -> dict[str, bool]:
    """Map ``lower``/``upper`` bound -> inclusive?, from the boundary predicates."""
    signature: dict[str, bool] = {}
    column = fact.timestamp_column.lower()
    for predicate in fact.boundary_predicates:
        key = predicate.key.lower()
        if " between " in key:
            signature["lower"] = True
            signature["upper"] = True
            continue
        match = _OP_RE.search(key)
        if match is None:
            continue
        operator = match.group(1)
        left = key[: match.start()]
        column_on_left = column in left
        if operator in ("<", "<="):
            bound = "upper" if column_on_left else "lower"
        else:
            bound = "lower" if column_on_left else "upper"
        signature[bound] = "=" in operator
    return signature


def check(
    canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext
) -> list[DiffFinding]:
    canonical_time = _primary_time(canonical)
    if canonical_time is None:
        return []
    candidate_time = _matching_time(candidate, canonical_time.timestamp_column)
    if candidate_time is None:
        return []

    if canonical_time.timestamp_column != candidate_time.timestamp_column:
        return [
            build_finding(
                reason_code=ReasonCode.P3_TIME_COLUMN,
                key=(
                    f"{canonical_time.timestamp_column}"
                    f"|{candidate_time.timestamp_column}"
                ),
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence="proven",
                canonical_fragment=canonical_time.raw_sql,
                candidate_fragment=candidate_time.raw_sql,
                details={
                    "canonical_column": canonical_time.timestamp_column,
                    "candidate_column": candidate_time.timestamp_column,
                },
                summary=(
                    f"Candidate buckets time by '{candidate_time.timestamp_column}' "
                    f"— canonical uses '{canonical_time.timestamp_column}'."
                ),
            )
        ]

    findings: list[DiffFinding] = []

    canonical_tz = (canonical_time.timezone or "").lower() or None
    candidate_tz = (candidate_time.timezone or "").lower() or None
    if canonical_tz != candidate_tz:
        findings.append(
            build_finding(
                reason_code=ReasonCode.P3_TIMEZONE,
                key=f"tz:{canonical_tz}|{candidate_tz}",
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence=(
                    "proven" if canonical_tz and candidate_tz else "heuristic"
                ),
                canonical_fragment=canonical_time.raw_sql,
                candidate_fragment=candidate_time.raw_sql,
                details={
                    "canonical_timezone": canonical_time.timezone,
                    "candidate_timezone": candidate_time.timezone,
                    "column": canonical_time.timestamp_column,
                },
                summary=(
                    f"Timezone conversion differs on '{canonical_time.timestamp_column}': "
                    f"canonical {canonical_time.timezone or 'none'} vs candidate "
                    f"{candidate_time.timezone or 'none'}."
                ),
            )
        )

    if (
        canonical_time.grain
        and candidate_time.grain
        and canonical_time.grain != candidate_time.grain
    ):
        findings.append(
            build_finding(
                reason_code=ReasonCode.P3_BOUNDARY,
                key=f"grain:{canonical_time.grain}|{candidate_time.grain}",
                canonical=canonical,
                candidate=candidate,
                severity="medium",
                confidence="proven",
                canonical_fragment=canonical_time.raw_sql,
                candidate_fragment=candidate_time.raw_sql,
                details={
                    "grain_diff": {
                        "canonical": canonical_time.grain,
                        "candidate": candidate_time.grain,
                    },
                    "column": canonical_time.timestamp_column,
                },
                summary=(
                    f"Time grain differs on '{canonical_time.timestamp_column}': "
                    f"canonical {canonical_time.grain} vs candidate "
                    f"{candidate_time.grain}."
                ),
            )
        )

    canonical_signature = _boundary_signature(canonical_time)
    candidate_signature = _boundary_signature(candidate_time)
    shared_bounds = sorted(canonical_signature.keys() & candidate_signature.keys())
    differing = [
        bound
        for bound in shared_bounds
        if canonical_signature[bound] != candidate_signature[bound]
    ]
    if differing:
        canonical_raw = " AND ".join(
            predicate.raw_sql for predicate in canonical_time.boundary_predicates
        )
        candidate_raw = " AND ".join(
            predicate.raw_sql for predicate in candidate_time.boundary_predicates
        )
        findings.append(
            build_finding(
                reason_code=ReasonCode.P3_BOUNDARY,
                key="boundary:" + ",".join(differing),
                canonical=canonical,
                candidate=candidate,
                severity="medium",
                confidence="proven",
                canonical_fragment=canonical_raw or canonical_time.raw_sql,
                candidate_fragment=candidate_raw or candidate_time.raw_sql,
                details={
                    "column": canonical_time.timestamp_column,
                    "bounds": {
                        bound: {
                            "canonical_inclusive": canonical_signature[bound],
                            "candidate_inclusive": candidate_signature[bound],
                        }
                        for bound in differing
                    },
                },
                summary=(
                    f"Window boundary inclusivity differs on "
                    f"'{canonical_time.timestamp_column}' "
                    f"({', '.join(differing)} bound)."
                ),
            )
        )

    return findings
