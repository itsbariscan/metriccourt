#!/usr/bin/env python
"""Summarize a WP-14 agent-loop run into the memo's results table.

Reads the per-shot artifacts written by ``wp14_agent_loop.py``
(``runs/wp14_loop/run<N>/{before,after}/analytics_agent_result.json``) and emits:

- ``runs/wp14_loop/summary.json`` — one record per shot, machine-readable;
- the markdown table that replaces ``<!-- RESULTS_TABLE -->`` in docs/agent_loop.md
  (``--markdown``), or an in-place rewrite of that placeholder (``--write-memo``).

**Two mention scopes, deliberately.** ``AgentResult.expected_mentions_hit`` is a
substring check over the whole transcript (PLAN.md fix #21) — but the transcript
includes the *tool-call JSON*, so a catalog search surfaces
``urn:li:glossaryTerm:MetricCourt.revenue`` even when its definition is blank. That
makes the transcript scope useless for a before/after contrast. This script therefore
also computes an **answer-scoped** hit set over the ``COMPLETE`` event's payload text
— what the agent actually told the user — and the table reports that one.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUNS = REPO_ROOT / "runs" / "wp14_loop"
# Committed copies of the shots below live in docs/evidence/wp14/ (runs/ is gitignored).
MEMO = REPO_ROOT / "docs" / "agent_loop.md"
PLACEHOLDER = "<!-- RESULTS_TABLE -->"

# Phrases that mean the answer is reporting the definition's ABSENCE, not citing it.
# Deliberately specific: a generic "no"/"not" token also matches the *filters* a real
# citation quotes ("non-test orders, not soft-deleted"), which would drop true citations.
_ABSENCE = re.compile(
    r"no governed documentation|empty description|no description|no definition"
    r"|missing (definition|description)|not documented|no documented|lacks a|without a"
)

# Quality "scores" the agent returns when it never actually assessed anything.
_PLACEHOLDER_QUALITY_REASONS = ("assessment unavailable", "no context lookups yet")


def sse_events(stdout: str) -> list[dict]:
    events: list[dict] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        try:
            payload = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            events.append(payload)
    return events


def answer_text(stdout: str) -> str:
    """The COMPLETE event's payload text — the answer the user actually sees."""
    texts = [
        str(ev.get("payload", {}).get("text", ""))
        for ev in sse_events(stdout)
        if ev.get("event") == "COMPLETE"
    ]
    return "\n".join(t for t in texts if t)


def quality(stdout: str) -> tuple[int | None, str | None, str | None]:
    """(score, label, reason) from the trailing ``== context-quality ==`` block."""
    match = re.search(r"== context-quality ==\s*(\{.*?\})\s*$", stdout, re.S)
    if not match:
        return None, None, None
    try:
        blob = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None, None, None
    reason = (blob.get("breakdown") or {}).get("reason")
    # A conversation the agent never assessed still gets a neutral score — drop it
    # rather than let a placeholder read as a measurement.
    if reason and reason.strip().lower() in _PLACEHOLDER_QUALITY_REASONS:
        return None, None, reason
    return blob.get("score"), blob.get("label"), reason


def cites_term(answer: str, term: str, metric: str) -> bool:
    """Does the ANSWER credit the glossary term as its source of definition?

    Two accepted forms, both checked case-insensitively:

    1. the qualified term id or its URN appears verbatim (``MetricCourt.revenue``);
    2. the answer refers to a glossary term/definition *for this metric* — the term's
       display name is just ``revenue``, so the agent naturally writes "the canonical
       `revenue` glossary definition" rather than the qualified id. Requiring the
       qualified id would fail a citation that is plainly a citation.

    Form 2 needs a glossary reference and the metric name in the SAME sentence, and that
    sentence must not be negated — in the "before" state the agent writes "the glossary
    term exists but has an empty description", which references the term only to report
    its absence and must not score as a citation.
    """
    lowered = answer.lower()
    if term.lower() in lowered or f"urn:li:glossaryterm:{term}".lower() in lowered:
        return True
    for sentence in re.split(r"(?<=[.!?\n])\s+", lowered):
        if not re.search(r"glossary\s+(term|definition|entry)", sentence):
            continue
        if metric.lower() not in sentence:
            continue
        if re.search(_ABSENCE, sentence):
            continue
        return True
    return False


def stream_error(stdout: str) -> str | None:
    """The first ``ERROR`` event's message, if the agent never produced an answer.

    A shot that errored out (LLM 402/timeout/provider fault) is **not a
    measurement** — the quality endpoint still returns a neutral placeholder
    score, which would silently masquerade as data. Callers must drop these.
    """
    for ev in sse_events(stdout):
        if ev.get("event") == "ERROR":
            err = ev.get("payload", {}).get("error", "")
            return str(err)[:300]
    return None


def shot(path: Path, mentions: list[str], term: str, metric: str) -> dict | None:
    if not path.exists():
        return None
    artifact = json.loads(path.read_text())
    stdout = artifact.get("stdout", "")
    answer = answer_text(stdout)
    score, label, reason = quality(stdout)
    lowered = answer.lower()
    error = stream_error(stdout)
    placeholder_quality = bool(
        reason and reason.strip().lower() in _PLACEHOLDER_QUALITY_REASONS
    )
    return {
        "failed": bool(error) or not answer.strip(),
        "failure": error or (None if answer.strip() else "agent produced no answer text"),
        "quality_unavailable": placeholder_quality,
        "artifact": str(path.relative_to(REPO_ROOT)),
        "quality_score": None
        if placeholder_quality
        else (score if score is not None else artifact.get("context_quality_score")),
        "quality_label": label,
        "quality_reason": reason,
        "answer_chars": len(answer),
        "answer_mentions_hit": [m for m in mentions if m.lower() in lowered],
        "answer_cites_term": cites_term(answer, term, metric),
        "answer_cites_term_verbatim": term.lower() in lowered,
        "transcript_mentions_hit": artifact.get("expected_mentions_hit", []),
    }


def build(runs_dir: Path, mentions: list[str], canonical: str, term: str) -> dict:
    metric = term.split(".")[-1]
    records = []
    for run_dir in sorted(
        (p for p in runs_dir.glob("run*") if p.is_dir()),
        key=lambda p: int(re.sub(r"\D", "", p.name) or 0),
    ):
        before = shot(run_dir / "before" / "analytics_agent_result.json", mentions, term, metric)
        after = shot(run_dir / "after" / "analytics_agent_result.json", mentions, term, metric)
        if before is None or after is None:
            continue
        records.append(
            {
                "run": int(re.sub(r"\D", "", run_dir.name) or 0),
                "before": before,
                "after": after,
                "valid": not (before["failed"] or after["failed"]),
                "after_selects_canonical": canonical.lower()
                in [m.lower() for m in after["answer_mentions_hit"]],
                "after_cites_term": after["answer_cites_term"],
            }
        )
    valid = [r for r in records if r["valid"]]
    blocked = [r for r in records if not r["valid"]]
    passing = sum(1 for r in valid if r["after_selects_canonical"] and r["after_cites_term"])
    return {
        "artifact": "wp14-agent-loop-summary",
        "canonical_asset": canonical,
        "term": term,
        "expected_mentions": mentions,
        "runs": records,
        "success_runs": passing,
        "valid_runs": len(valid),
        "blocked_runs": [
            {"run": r["run"], "reason": r["before"]["failure"] or r["after"]["failure"]}
            for r in blocked
        ],
        "total_runs": len(records),
        "passed": passing >= 4 and len(valid) >= 5,
    }


def markdown(summary: dict) -> str:
    canonical = summary["canonical_asset"]
    lines = [
        f"| run | before score | before selects `{canonical}` | before cites term | "
        f"after score | after selects `{canonical}` | after cites term | Δ |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in summary["runs"]:
        b, a = r["before"], r["after"]
        if not r["valid"]:
            reason = (b["failure"] or a["failure"] or "").split(" - ")[0]
            lines.append(
                f"| {r['run']} | — | — | — | — | — | — | **blocked** ({reason}) |"
            )
            continue
        bs, as_ = b["quality_score"], a["quality_score"]
        delta = f"**{as_ - bs:+d}**" if isinstance(bs, int) and isinstance(as_, int) else "n/a"
        fmt = lambda s: (  # noqa: E731
            f"**{s['quality_score']}** ({s['quality_label']})"
            if s["quality_label"]
            else (f"**{s['quality_score']}**" if s["quality_score"] is not None else "n/a*")
        )
        bl, al = fmt(b), fmt(a)
        b_sel = "yes" if canonical.lower() in [m.lower() for m in b["answer_mentions_hit"]] else "no"
        lines.append(
            f"| {r['run']} | {bl} | {b_sel} | "
            f"{'yes' if b['answer_cites_term'] else 'no'} | {al} | "
            f"{'yes' if r['after_selects_canonical'] else 'no'} | "
            f"{'yes' if r['after_cites_term'] else 'no'} | {delta} |"
        )
    total, passing = summary["valid_runs"], summary["success_runs"]
    scores = [
        (r["before"]["quality_score"], r["after"]["quality_score"])
        for r in summary["runs"]
        if r["valid"]
        and isinstance(r["before"]["quality_score"], int)
        and isinstance(r["after"]["quality_score"], int)
    ]
    lines.append("")
    if scores:
        b_avg = sum(b for b, _ in scores) / len(scores)
        a_avg = sum(a for _, a in scores) / len(scores)
        lines.append(
            f"Mean context-quality score: **before {b_avg:.1f} → after {a_avg:.1f}** "
            f"(n={len(scores)}); after-score was {min(a for _, a in scores)}–"
            f"{max(a for _, a in scores)} across runs."
        )
        lines.append("")
    if any(r["valid"] and (r["before"]["quality_unavailable"] or r["after"]["quality_unavailable"])
           for r in summary["runs"]):
        lines.append(
            "`n/a*` = the agent answered, but its quality endpoint returned *Assessment "
            "unavailable* for that conversation, so there is no score to report — the "
            "selection/citation columns are still measured from the answer text."
        )
        lines.append("")
    lines.append(
        f"**Measured success: {passing}/{total} valid runs** select `{canonical}` **and** cite "
        f"the glossary term in the *answer text*."
    )
    if summary["blocked_runs"]:
        blocked = ", ".join(str(r["run"]) for r in summary["blocked_runs"])
        lines.append("")
        lines.append(
            f"> **Incomplete measurement.** Run(s) {blocked} never reached the model, so they are "
            f"excluded rather than scored — the quality endpoint returns a neutral placeholder for "
            f"a conversation that produced no answer, which would otherwise read as data. "
            f"Acceptance (≥4/5) needs {5 - summary['valid_runs']} more valid run(s)."
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--canonical", default="fct_revenue")
    parser.add_argument("--term", default="MetricCourt.revenue")
    parser.add_argument(
        "--mentions", nargs="*", default=["fct_revenue", "150", "215", "MetricCourt.revenue"]
    )
    parser.add_argument("--write-memo", action="store_true")
    args = parser.parse_args()

    summary = build(args.runs_dir, args.mentions, args.canonical, args.term)
    if not summary["runs"]:
        print(f"no completed run pairs under {args.runs_dir}", flush=True)
        return 2
    (args.runs_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    table = markdown(summary)
    print(table)

    if args.write_memo:
        text = MEMO.read_text()
        if PLACEHOLDER not in text:
            print(f"\n{PLACEHOLDER} not found in {MEMO} — memo left unchanged")
            return 1
        MEMO.write_text(text.replace(PLACEHOLDER, table))
        print(f"\nwrote table into {MEMO.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
