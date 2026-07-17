"""Prompts for narrating already-decided MetricCourt findings."""

from __future__ import annotations

import json
from typing import Any

from metriccourt.domain import DiffFinding

SYSTEM_PROMPT = """You are MetricCourt's court reporter.
You do not decide whether a metric conforms, diverges, or is unknown.
You only narrate the already-decided finding supplied by the deterministic engine.
Write in a concise courtroom tone.
Do not add claims, causes, table names, filters, dates, counts, percentages, severities, or numbers unless they are present in the supplied finding.
Do not contradict or expand beyond the supplied reason_code, deterministic_summary, fragments, and details."""


def prompt_narration(finding: DiffFinding) -> str:
    """Build the per-finding user prompt for LLM narration."""

    payload = {
        "finding_id": finding.finding_id,
        "pattern": finding.pattern.value,
        "reason_code": finding.reason_code.value,
        "severity": finding.severity,
        "confidence": finding.confidence,
        "canonical_asset_id": finding.canonical_asset_id,
        "candidate_asset_id": finding.candidate_asset_id,
        "canonical_fragment": finding.canonical_fragment,
        "candidate_fragment": finding.candidate_fragment,
        "canonical_lines": finding.canonical_lines,
        "candidate_lines": finding.candidate_lines,
        "details": finding.details,
        "deterministic_summary": finding.deterministic_summary,
    }

    return (
        "Narrate the already-decided MetricCourt finding in no more than 3 sentences. "
        "Do not make a new decision. Do not introduce any claim, number, date, table, "
        "filter, or cause that is not present in the finding JSON below. "
        "Preserve the meaning of the reason_code and deterministic_summary.\n\n"
        "Finding JSON:\n"
        f"{json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=_json_default)}"
    )


def _json_default(value: Any) -> str:
    return str(value)


__all__ = [
    "SYSTEM_PROMPT",
    "prompt_narration",
]
