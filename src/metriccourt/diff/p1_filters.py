"""P1 — filter (conjunct-set) divergence.

Set-diffs the normalized ``PredicateFact.key`` values of the two fingerprints.
Canonical-only conjuncts -> ``P1_FILTER_MISSING`` (severity ``high`` when the
predicate's concept is one of ``context.required_filter_concepts``);
candidate-only conjuncts -> ``P1_FILTER_EXTRA``. ``details["concept"]`` is
always present (possibly ``None``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from metriccourt.diff._shared import build_finding
from metriccourt.domain import DiffFinding, PredicateFact, ReasonCode, SqlSemantics

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a runtime cycle
    from metriccourt.diff.engine import DiffContext


def _severity(
    fact: PredicateFact, context: DiffContext
) -> Literal["high", "medium"]:
    if fact.concept and fact.concept in context.required_filter_concepts:
        return "high"
    return "medium"


def check(
    canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext
) -> list[DiffFinding]:
    canonical_by_key = {fact.key: fact for fact in canonical.filters}
    candidate_by_key = {fact.key: fact for fact in candidate.filters}

    findings: list[DiffFinding] = []

    for key in sorted(canonical_by_key.keys() - candidate_by_key.keys()):
        fact = canonical_by_key[key]
        findings.append(
            build_finding(
                reason_code=ReasonCode.P1_FILTER_MISSING,
                key=f"{fact.clause}:{key}",
                canonical=canonical,
                candidate=candidate,
                severity=_severity(fact, context),
                confidence="proven",
                canonical_fragment=fact.raw_sql,
                candidate_fragment=None,
                details={
                    "concept": fact.concept,
                    "clause": fact.clause,
                    "predicate_key": key,
                },
                summary=(
                    f"Candidate is missing the canonical filter `{fact.raw_sql}`"
                    + (f" (concept: {fact.concept})" if fact.concept else "")
                    + "."
                ),
            )
        )

    for key in sorted(candidate_by_key.keys() - canonical_by_key.keys()):
        fact = candidate_by_key[key]
        findings.append(
            build_finding(
                reason_code=ReasonCode.P1_FILTER_EXTRA,
                key=f"{fact.clause}:{key}",
                canonical=canonical,
                candidate=candidate,
                severity="medium",
                confidence="proven",
                canonical_fragment=None,
                candidate_fragment=fact.raw_sql,
                details={
                    "concept": fact.concept,
                    "clause": fact.clause,
                    "predicate_key": key,
                },
                summary=(
                    f"Candidate adds a filter absent from the canonical: "
                    f"`{fact.raw_sql}`"
                    + (f" (concept: {fact.concept})" if fact.concept else "")
                    + "."
                ),
            )
        )

    return findings
