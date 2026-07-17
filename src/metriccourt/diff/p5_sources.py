"""P5 — source-table divergence.

Compares leaf-source sets: candidate's ``asset.lineage.leaf_sources``, falling
back to ``datahub_upstreams``, falling back to the parsed ``source_tables``.
Zero overlap between the two resolved sets (or a resolvable primary-measure
relation that differs) proves the candidate reads the metric from somewhere
else entirely -> ``P5_SOURCE_DIVERGED``. A candidate that adds a detail table
while keeping the canonical primary source is NOT a P5 case — the grain risk
of that extra table belongs to P2.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from metriccourt.diff._shared import base_name, build_finding, primary_aggregate
from metriccourt.domain import DiffFinding, ReasonCode, SqlSemantics

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a runtime cycle
    from metriccourt.diff.engine import DiffContext

_QUALIFIED_RE = re.compile(r"^([A-Za-z_][\w]*)\.[\w]+$")


def _resolved_sources(semantics: SqlSemantics) -> tuple[tuple[str, ...], str]:
    """Best available source set and the name of where it came from."""
    lineage = semantics.asset.lineage
    if lineage.leaf_sources:
        return lineage.leaf_sources, "leaf_sources"
    if lineage.datahub_upstreams:
        return lineage.datahub_upstreams, "datahub_upstreams"
    return semantics.source_tables, "source_tables"


def _measure_relation(semantics: SqlSemantics, metric_name: str) -> str | None:
    """Base name of the relation feeding the primary aggregate, if resolvable.

    Resolves the aggregate expression's qualifier through ``table_aliases``.
    Subquery/CTE qualifiers (``_q_0`` style) do not resolve to a concrete
    relation — return ``None`` rather than guess.
    """
    aggregate = primary_aggregate(semantics, metric_name)
    if aggregate is None:
        return None
    match = _QUALIFIED_RE.match(aggregate.expression_raw_sql.strip().lower())
    if match is None:
        return None
    relation = semantics.table_aliases.get(match.group(1))
    if not relation or base_name(relation).startswith("_q"):
        return None
    return base_name(relation)


def check(
    canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext
) -> list[DiffFinding]:
    canonical_sources, canonical_kind = _resolved_sources(canonical)
    candidate_sources, candidate_kind = _resolved_sources(candidate)
    if not canonical_sources or not candidate_sources:
        return []  # nothing provable — never guess

    canonical_bases = {base_name(source) for source in canonical_sources}
    candidate_bases = {base_name(source) for source in candidate_sources}

    details = {
        "canonical_sources": sorted(canonical_sources),
        "candidate_sources": sorted(candidate_sources),
        "canonical_resolution": canonical_kind,
        "candidate_resolution": candidate_kind,
    }

    if not (canonical_bases & candidate_bases):
        confidence = (
            "proven"
            if "source_tables" not in (canonical_kind, candidate_kind)
            else "heuristic"
        )
        return [
            build_finding(
                reason_code=ReasonCode.P5_SOURCE_DIVERGED,
                key="|".join(sorted(canonical_bases) + sorted(candidate_bases)),
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence=confidence,  # type: ignore[arg-type]
                canonical_fragment=", ".join(canonical.source_tables) or None,
                candidate_fragment=", ".join(candidate.source_tables) or None,
                details=details,
                summary=(
                    "Candidate reads from a disjoint source set "
                    f"({', '.join(sorted(candidate_bases))}) — canonical reads "
                    f"from {', '.join(sorted(canonical_bases))}; no shared leaf source."
                ),
            )
        ]

    canonical_measure = _measure_relation(canonical, context.metric.name)
    candidate_measure = _measure_relation(candidate, context.metric.name)
    if (
        canonical_measure
        and candidate_measure
        and canonical_measure != candidate_measure
    ):
        details["canonical_measure_relation"] = canonical_measure
        details["candidate_measure_relation"] = candidate_measure
        return [
            build_finding(
                reason_code=ReasonCode.P5_SOURCE_DIVERGED,
                key=f"measure:{canonical_measure}|{candidate_measure}",
                canonical=canonical,
                candidate=candidate,
                severity="high",
                confidence="heuristic",
                canonical_fragment=", ".join(canonical.source_tables) or None,
                candidate_fragment=", ".join(candidate.source_tables) or None,
                details=details,
                summary=(
                    f"Primary measure is read from '{candidate_measure}' in the "
                    f"candidate but from '{canonical_measure}' in the canonical."
                ),
            )
        ]

    return []
