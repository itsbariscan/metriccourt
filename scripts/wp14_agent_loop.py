#!/usr/bin/env python
"""WP-14 driver: N x (reset -> before -> write-back -> after) against the live stack.

Each iteration is a genuine, self-contained before/after cycle:

1. **reset** — remove MetricCourt's artifacts from the catalog: blank the glossary
   term *definition* (the load-bearing one — see docs/agent_loop.md §4), drop the
   structured properties, detach the term, strip the tags, and remove the
   sentinel-delimited doc blocks from the divergent assets.
2. **before** — ask the metric's question in a fresh agent conversation; record the
   context-quality score, whether the canonical asset was selected, and whether the
   glossary term was cited.
3. **write-back** — ``metriccourt run --write-back`` re-derives and re-applies the
   full artifact set (the shipped path, so "after" is exactly what the demo produces).
4. **after** — ask the same question in another fresh conversation; record the same three.

Writes ``<out>/results.json`` (one object per run plus the aggregate) and prints the
markdown table that goes into ``docs/agent_loop.md``.

Usage:
    PYTHONPATH=src .venv/bin/python scripts/wp14_agent_loop.py --runs 5

Requires the live stack (GMS :8080, postgres :5433, analytics-agent :8100) and the
agent env from docs/agent_smoke.md (ANALYTICS_AGENT_CONFIG_DIR,
METRICCOURT_ANALYTICS_AGENT_BIN).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from datahub.emitter.mcp import MetadataChangeProposalWrapper  # noqa: E402
from datahub.emitter.rest_emitter import DatahubRestEmitter  # noqa: E402
from datahub.ingestion.graph.client import DataHubGraph, DatahubClientConfig  # noqa: E402
from datahub.metadata.schema_classes import (  # noqa: E402
    AuditStampClass,
    EditableDatasetPropertiesClass,
    GlobalTagsClass,
    GlossaryTermInfoClass,
    GlossaryTermsClass,
    StructuredPropertiesClass,
)

from metriccourt.analytics_agent import (  # noqa: E402
    RESULT_ARTIFACT_NAME,
    load_questions,
    run_analytics_agent_question,
)
from metriccourt.datahub.writeback import (  # noqa: E402
    SENTINEL_END,
    DataHubWriteback,
    sentinel_start,
)
from metriccourt.orchestrator import run_metriccourt  # noqa: E402

_ACTOR = "urn:li:corpuser:datahub"


def _audit_stamp() -> AuditStampClass:
    return AuditStampClass(time=0, actor=_ACTOR)


def strip_sentinel_block(existing: str, metric_name: str) -> str:
    """Inverse of ``merge_sentinel_block``: drop the metriccourt block, keep the rest."""
    start_marker = sentinel_start(metric_name)
    lines = existing.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == start_marker), None)
    if start is None:
        return existing
    end = next(
        (i for i in range(start, len(lines)) if lines[i].strip() == SENTINEL_END),
        len(lines) - 1,
    )
    return "\n".join(lines[:start] + lines[end + 1 :]).strip("\n")


def reset_catalog(plan, gms: str) -> list[str]:
    """Remove MetricCourt's artifacts so the catalog is genuinely 'before'."""
    emitter = DatahubRestEmitter(gms_server=gms)
    graph = DataHubGraph(DatahubClientConfig(server=gms))
    removed: list[str] = []

    # 1. blank the term DEFINITION (associations alone are not a real 'before')
    emitter.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=plan.term_urn,
            aspect=GlossaryTermInfoClass(
                name=plan.term_payload.name,
                definition="",
                termSource=plan.term_payload.term_source,
            ),
        )
    )
    removed.append(f"definition blanked: {plan.term_urn}")

    # 2. structured properties off the canonical dataset
    emitter.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=plan.canonical_dataset_urn,
            aspect=StructuredPropertiesClass(properties=[]),
        )
    )
    removed.append(f"structured properties cleared: {plan.canonical_dataset_urn}")

    # 3. term associations
    for dataset_urn in plan.term_attaches:
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=dataset_urn,
                aspect=GlossaryTermsClass(terms=[], auditStamp=_audit_stamp()),
            )
        )
        removed.append(f"term detached: {dataset_urn}")

    # 4. tags
    for dataset_urn in sorted({d for d, _ in plan.tag_attaches}):
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=dataset_urn, aspect=GlobalTagsClass(tags=[])
            )
        )
        removed.append(f"tags cleared: {dataset_urn}")

    # 5. sentinel doc blocks (they name the canonical asset — must go too)
    for dataset_urn, _block in plan.doc_blocks:
        aspect = graph.get_aspect(dataset_urn, EditableDatasetPropertiesClass)
        if aspect is None or not aspect.description:
            continue
        stripped = strip_sentinel_block(aspect.description, plan.metric_name)
        if stripped == aspect.description:
            continue
        aspect.description = stripped
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(entityUrn=dataset_urn, aspect=aspect)
        )
        removed.append(f"doc block removed: {dataset_urn}")

    return removed


def ask(question: str, out_dir: Path, gms: str, postgres_uri: str) -> dict:
    """One agent ask; returns the measured shot."""
    out_dir.mkdir(parents=True, exist_ok=True)
    result = run_analytics_agent_question(
        question=question,
        datahub_url=gms,
        postgres_uri=postgres_uri,
        out_dir=out_dir,
        no_llm=False,
    )
    artifact_path = out_dir / RESULT_ARTIFACT_NAME
    artifact = json.loads(artifact_path.read_text()) if artifact_path.exists() else {}
    hits = set(result.expected_mentions_hit)
    return {
        "attempted": result.attempted,
        "skipped_reason": result.skipped_reason,
        "quality_score": artifact.get("context_quality_score"),
        "mentions_hit": sorted(hits),
        "artifact": str(artifact_path.relative_to(REPO_ROOT))
        if artifact_path.exists()
        else None,
    }


def write_back(metric: str, config: Path, manifest: Path, gms: str, out_dir: Path) -> int:
    proc = subprocess.run(
        [
            sys.executable, "-m", "metriccourt.cli", "run",
            "--metric", metric,
            "--config", str(config),
            "--manifest", str(manifest),
            "--datahub-url", gms,
            "--write-back", "--no-llm",
            "--out", str(out_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "PYTHONPATH": str(REPO_ROOT / "src")},
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:], file=sys.stderr)
        print(proc.stderr[-2000:], file=sys.stderr)
    return proc.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--metric", default="revenue")
    parser.add_argument("--config", type=Path, default=REPO_ROOT / "configs/metriccourt.demo.yml")
    parser.add_argument(
        "--manifest", type=Path, default=REPO_ROOT / "demo/dbt/target/manifest.json"
    )
    parser.add_argument("--gms", default="http://localhost:8080")
    parser.add_argument(
        "--postgres-uri", default="postgresql+psycopg2://metriccourt:metriccourt@localhost:5433/metriccourt"
    )
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "runs/wp14_loop")
    parser.add_argument("--reset-only", action="store_true")
    args = parser.parse_args()

    questions = load_questions(REPO_ROOT / "demo" / "questions.yml")
    if args.metric not in questions:
        print(f"no question for metric {args.metric!r} in demo/questions.yml", file=sys.stderr)
        return 2
    question = str(questions[args.metric]["question"])
    canonical_name = f"fct_{args.metric}"
    term_substring = f"MetricCourt.{args.metric}"

    args.out.mkdir(parents=True, exist_ok=True)

    # One pipeline run (no write-back) gives the verdict the reset plan is built from.
    print("==> building the write-back plan (pipeline run, no write-back)")
    run_result = run_metriccourt(
        metric_name=args.metric,
        config_path=args.config,
        manifest_path=args.manifest,
        out_dir=args.out / "plan_run",
        datahub_url=args.gms,
        write_back=False,
        no_llm=True,
    )
    plan = DataHubWriteback(datahub_url=args.gms).build_plan(
        run_result.metric_verdict, run_result.run_id
    )
    print(f"    term={plan.term_urn}  canonical={plan.canonical_dataset_urn}")
    print(f"    {len(plan.tag_attaches)} tag attaches, {len(plan.doc_blocks)} doc blocks")

    if args.reset_only:
        for line in reset_catalog(plan, args.gms):
            print(f"    {line}")
        return 0

    rows: list[dict] = []
    for run_no in range(1, args.runs + 1):
        print(f"\n==> run {run_no}/{args.runs}: reset")
        reset_catalog(plan, args.gms)

        print(f"==> run {run_no}/{args.runs}: BEFORE ask")
        before = ask(question, args.out / f"run{run_no}" / "before", args.gms, args.postgres_uri)
        print(f"    quality={before['quality_score']} mentions={before['mentions_hit']}")

        print(f"==> run {run_no}/{args.runs}: write-back")
        rc = write_back(args.metric, args.config, args.manifest, args.gms, args.out / f"run{run_no}" / "writeback")
        if rc != 0:
            print(f"    write-back FAILED (rc={rc}) — aborting", file=sys.stderr)
            return rc

        print(f"==> run {run_no}/{args.runs}: AFTER ask")
        after = ask(question, args.out / f"run{run_no}" / "after", args.gms, args.postgres_uri)
        print(f"    quality={after['quality_score']} mentions={after['mentions_hit']}")

        rows.append(
            {
                "run": run_no,
                "before": before,
                "after": after,
                "after_selects_canonical": canonical_name
                in [m.lower() for m in after["mentions_hit"]],
                "after_cites_term": term_substring.lower()
                in [m.lower() for m in after["mentions_hit"]],
            }
        )

    passing = sum(1 for r in rows if r["after_selects_canonical"] and r["after_cites_term"])
    payload = {
        "artifact": "wp14-agent-loop",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "metric": args.metric,
        "question": question,
        "runs": rows,
        "success_runs": passing,
        "total_runs": len(rows),
        "acceptance": ">=4/5 after-runs select the canonical asset AND cite the term",
        "passed": passing >= 4,
    }
    (args.out / "results.json").write_text(json.dumps(payload, indent=2) + "\n")

    print("\n| run | before score | before selects `fct_revenue` | before cites term | "
          "after score | after selects `fct_revenue` | after cites term | Δ |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        b, a = r["before"], r["after"]
        bs, as_ = b["quality_score"], a["quality_score"]
        delta = f"{as_ - bs:+d}" if isinstance(bs, int) and isinstance(as_, int) else "n/a"
        bsel = "yes" if canonical_name in [m.lower() for m in b["mentions_hit"]] else "no"
        bcite = "yes" if term_substring.lower() in [m.lower() for m in b["mentions_hit"]] else "no"
        asel = "yes" if r["after_selects_canonical"] else "no"
        acite = "yes" if r["after_cites_term"] else "no"
        print(
            f"| {r['run']} | {bs} | {bsel} | {bcite} | {as_} | {asel} | {acite} | {delta} |"
        )
    print(f"\n**Success: {passing}/{len(rows)}** (acceptance >=4/5)")
    return 0 if passing >= 4 else 1


if __name__ == "__main__":
    raise SystemExit(main())
