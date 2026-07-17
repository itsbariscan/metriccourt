"""Deterministic narration templates for already-decided findings.

These templates never decide, infer, score, or reclassify a finding. They only
turn fields already present on :class:`DiffFinding` into stable courtroom-toned
prose.
"""

from __future__ import annotations

from typing import Any

from metriccourt.domain import DiffFinding, ReasonCode

TEMPLATE_REASON_CODES: tuple[ReasonCode, ...] = (
    ReasonCode.P1_FILTER_MISSING,
    ReasonCode.P1_FILTER_EXTRA,
    ReasonCode.P2_GRAIN_FANOUT,
    ReasonCode.P3_TIME_COLUMN,
    ReasonCode.P3_TIMEZONE,
    ReasonCode.P3_BOUNDARY,
    ReasonCode.P4_AGG_FUNC,
    ReasonCode.P4_AGG_ARG,
    ReasonCode.P4_DISTINCTNESS,
    ReasonCode.P5_SOURCE_DIVERGED,
)


def template_narration(finding: DiffFinding) -> str:
    """Return non-empty deterministic prose for every supported reason code.

    The explicit reason-code set check is intentional. If a new
    :class:`ReasonCode` member is added without a corresponding narration case,
    tests and runtime calls fail loudly rather than silently producing generic
    prose.
    """

    _assert_exhaustive_reason_codes()

    concept = _concept(finding)
    fragments = _fragments(finding)
    deltas = _deltas(finding)
    summary = _summary(finding)

    match finding.reason_code:
        case ReasonCode.P1_FILTER_MISSING:
            return (
                f"The Court records a filter omission for {concept}: the candidate lacks a "
                f"canonical predicate already proven material to the metric. {fragments} "
                f"Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P1_FILTER_EXTRA:
            return (
                f"The Court records an extra filter for {concept}: the candidate applies a "
                f"predicate not present in the canonical metric definition. {fragments} "
                f"Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P2_GRAIN_FANOUT:
            return (
                f"The Court records a join-grain fanout issue for {concept}: the decided "
                f"finding identifies candidate join behavior that can change the metric grain. "
                f"{fragments} Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P3_TIME_COLUMN:
            return (
                f"The Court records a time-column difference for {concept}: the candidate and "
                f"canonical definitions rely on different decided timestamp evidence. {fragments} "
                f"Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P3_TIMEZONE:
            return (
                f"The Court records a timezone difference for {concept}: the decided evidence "
                f"shows the time interpretation diverges between canonical and candidate SQL. "
                f"{fragments} Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P3_BOUNDARY:
            return (
                f"The Court records a time-boundary difference for {concept}: the candidate's "
                f"window boundary evidence does not match the canonical definition. {fragments} "
                f"Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P4_AGG_FUNC:
            return (
                f"The Court records an aggregation-function difference for {concept}: the "
                f"candidate uses a decided aggregate function that differs from the canonical "
                f"metric. {fragments} Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P4_AGG_ARG:
            return (
                f"The Court records an aggregation-argument difference for {concept}: the "
                f"candidate aggregates different decided expression evidence than the canonical "
                f"metric. {fragments} Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P4_DISTINCTNESS:
            return (
                f"The Court records an aggregation-distinctness difference for {concept}: the "
                f"candidate and canonical definitions differ on decided distinct handling. "
                f"{fragments} Deterministic summary: {summary}; {deltas}."
            )
        case ReasonCode.P5_SOURCE_DIVERGED:
            return (
                f"The Court records a source-table difference for {concept}: the candidate draws "
                f"from decided source evidence that diverges from the canonical metric. {fragments} "
                f"Deterministic summary: {summary}; {deltas}."
            )

    raise AssertionError(f"Unhandled ReasonCode in narration template: {finding.reason_code!r}")


def _assert_exhaustive_reason_codes() -> None:
    known = set(ReasonCode)
    handled = set(TEMPLATE_REASON_CODES)
    if known != handled:
        missing = sorted(code.value for code in known - handled)
        extra = sorted(code.value for code in handled - known)
        raise AssertionError(
            "Narration templates are not exhaustive for ReasonCode; "
            f"missing={missing}, extra={extra}"
        )


def _concept(finding: DiffFinding) -> str:
    details = finding.details or {}
    raw_concept = details.get("concept") or "the metric concept"
    return _format_value(raw_concept)


def _summary(finding: DiffFinding) -> str:
    return _format_value(finding.deterministic_summary)


def _fragments(finding: DiffFinding) -> str:
    return (
        f"Canonical fragment: {_format_value(finding.canonical_fragment)}. "
        f"Candidate fragment: {_format_value(finding.candidate_fragment)}."
    )


def _deltas(finding: DiffFinding) -> str:
    details = finding.details or {}
    preferred_exact_keys = {
        "delta",
        "deltas",
        "difference",
        "differences",
        "missing",
        "extra",
        "expected",
        "observed",
        "canonical_value",
        "candidate_value",
        "canonical_values",
        "candidate_values",
    }

    selected_keys: list[str] = []
    for key in sorted(details, key=str):
        lowered = str(key).lower()
        if lowered in preferred_exact_keys or "delta" in lowered:
            selected_keys.append(str(key))

    if not selected_keys:
        return "deltas: not specified"

    rendered = "; ".join(f"{key}={_format_value(details[key])}" for key in selected_keys)
    return f"deltas: {rendered}"


def _format_value(value: Any) -> str:
    if value is None:
        return "not specified"

    if isinstance(value, dict):
        if not value:
            return "none"
        return "; ".join(
            f"{_format_value(key)}={_format_value(value[key])}"
            for key in sorted(value, key=str)
        )

    if isinstance(value, (tuple, list)):
        if not value:
            return "none"
        return ", ".join(_format_value(item) for item in value)

    if isinstance(value, (set, frozenset)):
        if not value:
            return "none"
        return ", ".join(_format_value(item) for item in sorted(value, key=str))

    text = str(value).strip()
    if not text:
        return "not specified"
    return " ".join(text.split())


__all__ = [
    "TEMPLATE_REASON_CODES",
    "template_narration",
]
