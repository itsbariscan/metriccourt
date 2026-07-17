"""Narration orchestration for MetricCourt run results.

This module never decides findings. It only fills ``DiffFinding.narration`` and
sets ``RunResult.llm_used``. Frozen pydantic models are rebuilt with
``model_copy(update=...)``.
"""

from __future__ import annotations

from metriccourt.domain import DiffFinding, RunResult
from metriccourt.llm.client import NarrationUnavailable, OpenAICompatibleChatClient
from metriccourt.llm.prompts import SYSTEM_PROMPT, prompt_narration
from metriccourt.llm.templates import template_narration


def narrate_findings(run_result: RunResult, no_llm: bool) -> RunResult:
    """Return a new run result with narration filled for every finding.

    ``no_llm=True`` uses deterministic templates only and forces
    ``llm_used=False``.

    When LLM narration is allowed, each finding is attempted independently.
    LLM unavailability never crashes the run; the affected finding falls back
    to the deterministic template. ``llm_used`` is true only when at least one
    finding successfully receives LLM-generated narration.
    """

    client: OpenAICompatibleChatClient | None = None
    llm_used = False
    narrated_asset_verdicts = []

    for asset_verdict in run_result.metric_verdict.asset_verdicts:
        narrated_findings = []

        for finding in asset_verdict.findings:
            if no_llm:
                narrated_finding = _with_template_narration(finding)
                used_llm_for_finding = False
            else:
                if client is None:
                    client = OpenAICompatibleChatClient.from_env()
                narrated_finding, used_llm_for_finding = _narrate_one_with_optional_llm(
                    finding=finding,
                    client=client,
                )

            narrated_findings.append(narrated_finding)
            llm_used = llm_used or used_llm_for_finding

        narrated_asset_verdicts.append(
            asset_verdict.model_copy(update={"findings": tuple(narrated_findings)})
        )

    narrated_metric_verdict = run_result.metric_verdict.model_copy(
        update={"asset_verdicts": tuple(narrated_asset_verdicts)}
    )

    return run_result.model_copy(
        update={
            "metric_verdict": narrated_metric_verdict,
            "llm_used": False if no_llm else llm_used,
        }
    )


def _narrate_one_with_optional_llm(
    finding: DiffFinding,
    client: OpenAICompatibleChatClient,
) -> tuple[DiffFinding, bool]:
    try:
        narration = client.chat(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt_narration(finding),
        ).strip()
        if not narration:
            raise NarrationUnavailable("LLM returned empty narration")

        return finding.model_copy(update={"narration": narration}), True
    except NarrationUnavailable:
        return _with_template_narration(finding), False
    except Exception:  # noqa: BLE001 - narration must never crash a run
        return _with_template_narration(finding), False


def _with_template_narration(finding: DiffFinding) -> DiffFinding:
    return finding.model_copy(update={"narration": template_narration(finding)})


__all__ = ["narrate_findings"]
