"""P2 — join-grain fan-out.

Fires when the candidate adds a ``fanout_risk`` join that the canonical does
not have AND a fan-out-vulnerable aggregate sits above it (non-distinct SUM,
``COUNT(*)``, non-distinct COUNT) without grain restoration. Grain
restoration recognized from the fingerprint: a DISTINCT aggregate (excluded
by the vulnerability test itself) or a GROUP BY that includes one of the
join-key columns. Pre-aggregated subqueries never surface as ``fanout_risk``
joins in the fingerprint, so they are excluded upstream by construction.

``confidence`` is ``"proven"`` when a dbt-test-backed ``TableProfile`` for the
joined relation shows the join columns cover none of its unique keys;
``"heuristic"`` when the fan-out classification is naming-based only.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from metriccourt.analysis.semantics import TableProfile
from metriccourt.diff._shared import (
    aggregate_sql,
    base_name,
    build_finding,
    primary_aggregate,
)
from metriccourt.domain import (
    AggregateFact,
    DiffFinding,
    JoinFact,
    ReasonCode,
    SqlSemantics,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a runtime cycle
    from metriccourt.diff.engine import DiffContext

_COLUMN_REF_RE = re.compile(r"([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)")
_USING_RE = re.compile(r"^using:([A-Za-z_][\w]*)$")


def _join_columns(join: JoinFact) -> set[str]:
    """All column names referenced by the join's equality conditions."""
    columns: set[str] = set()
    for key in join.condition_keys:
        using = _USING_RE.match(key)
        if using:
            columns.add(using.group(1).lower())
            continue
        for _qualifier, column in _COLUMN_REF_RE.findall(key):
            columns.add(column.lower())
    return columns


def _right_side_columns(join: JoinFact) -> set[str]:
    """Column names qualified by the join's right-hand relation."""
    right_base = base_name(join.right_ref)
    if not right_base:
        return set()
    columns: set[str] = set()
    for key in join.condition_keys:
        using = _USING_RE.match(key)
        if using:
            columns.add(using.group(1).lower())
            continue
        for qualifier, column in _COLUMN_REF_RE.findall(key):
            if _refers_to(qualifier.lower(), right_base):
                columns.add(column.lower())
    return columns


def _refers_to(qualifier: str, right_base: str) -> bool:
    """Does this column qualifier plausibly name the right-hand relation?

    Matches both alias styles the normalizer produces: fully qualified
    (``metriccourt_staging_stg_order_items`` for ``stg_order_items``) and
    stg-prefix-stripped (``order_items``).
    """
    return (
        qualifier == right_base
        or qualifier.endswith(f"_{right_base}")
        or right_base.endswith(f"_{qualifier}")
    )


def _group_by_columns(semantics: SqlSemantics) -> set[str]:
    return {base_name(key) for key in semantics.group_by_keys if key}


def _vulnerable(aggregate: AggregateFact) -> bool:
    if aggregate.distinct:
        return False  # count(distinct pk) restores the grain
    return aggregate.function in ("sum", "count")


def _profile_for(
    right_ref: str | None, profiles: dict[str, TableProfile]
) -> TableProfile | None:
    right_base = base_name(right_ref)
    if not right_base:
        return None
    for key, profile in profiles.items():
        if base_name(key) == right_base or base_name(profile.relation) == right_base:
            return profile
    return None


def _confidence(
    join: JoinFact, context: DiffContext
) -> str:
    profile = _profile_for(join.right_ref, context.table_profiles)
    right_columns = _right_side_columns(join)
    if (
        profile is not None
        and profile.source == "dbt_tests"
        and profile.unique_keys
        and right_columns
        and not any(
            {column.lower() for column in unique_key} <= right_columns
            for unique_key in profile.unique_keys
            if unique_key
        )
    ):
        return "proven"
    return "heuristic"


def check(
    canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext
) -> list[DiffFinding]:
    aggregate = primary_aggregate(candidate, context.metric.name)
    if aggregate is None or not _vulnerable(aggregate):
        return []

    canonical_join_bases = {
        base_name(join.right_ref) for join in canonical.joins if join.right_ref
    }
    group_columns = _group_by_columns(candidate)

    findings: list[DiffFinding] = []
    for join in candidate.joins:
        if join.cardinality != "fanout_risk":
            continue
        right_base = base_name(join.right_ref)
        if right_base and right_base in canonical_join_bases:
            continue  # canonical carries the same join — not a divergence
        join_columns = _join_columns(join)
        if join_columns and join_columns & group_columns:
            continue  # grain restored: grouping by the join key
        findings.append(
            build_finding(
                reason_code=ReasonCode.P2_GRAIN_FANOUT,
                key=join.key,
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence=_confidence(join, context),  # type: ignore[arg-type]
                canonical_fragment=None,
                candidate_fragment=join.raw_sql,
                details={
                    "join_key": join.key,
                    "right_relation": join.right_ref,
                    "cardinality": join.cardinality,
                    "vulnerable_aggregate": aggregate.key,
                    "canonical_equivalent_join": None,
                },
                summary=(
                    f"Candidate joins fan-out relation "
                    f"'{right_base or join.right_ref}' absent from the canonical, "
                    f"and aggregates with {aggregate_sql(aggregate)} without "
                    "restoring the grain — rows can multiply the measure."
                ),
            )
        )
    return findings
