"""Typer command-line interface for MetricCourt.

Subcommands import their layers lazily so ``metriccourt run --no-llm`` works
with only the analysis+diff layers installed.
"""

from __future__ import annotations

import html as html_module
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import typer

from metriccourt.domain import RunResult
from metriccourt.util.logging import configure_logging, get_logger
from metriccourt.util.paths import ensure_out_dir

LOGGER = get_logger(__name__)

app = typer.Typer(
    name="metriccourt",
    help="Reconcile metric definitions across a dbt + DataHub stack.",
    no_args_is_help=True,
)


@app.callback()
def main(
    ctx: typer.Context,
    no_llm: bool = typer.Option(
        False, "--no-llm", help="Disable optional LLM narration globally."
    ),
) -> None:
    configure_logging()
    ctx.obj = ctx.obj or {}
    ctx.obj["no_llm"] = no_llm


@app.command()
def run(
    ctx: typer.Context,
    metric: str = typer.Option(..., "--metric", help="Metric name to reconcile."),
    config: Path = typer.Option(
        ...,
        "--config",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="MetricCourt YAML configuration.",
    ),
    manifest: Path = typer.Option(
        ...,
        "--manifest",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="dbt manifest.json path.",
    ),
    datahub_url: str | None = typer.Option(
        None, "--datahub-url", help="DataHub GMS URL (write-back / agent steps)."
    ),
    write_back: bool = typer.Option(
        False,
        "--write-back",
        help="Attempt DataHub write-back when the write-back layer is installed.",
    ),
    analytics_agent: bool = typer.Option(
        False,
        "--analytics-agent",
        help="Attempt the optional analytics-agent step when installed.",
    ),
    no_llm: bool = typer.Option(
        False, "--no-llm", help="Disable optional LLM narration for this run."
    ),
    out: Path = typer.Option(
        ...,
        "--out",
        file_okay=False,
        dir_okay=True,
        help="Output directory for run_result.json and index.html.",
    ),
) -> None:
    """Run MetricCourt for one configured metric."""
    effective_no_llm = bool(no_llm or (ctx.obj or {}).get("no_llm", False))

    from metriccourt.orchestrator import run_metriccourt

    result = run_metriccourt(
        metric_name=metric,
        config_path=config,
        manifest_path=manifest,
        out_dir=out,
        datahub_url=datahub_url,
        write_back=write_back,
        analytics_agent=analytics_agent,
        no_llm=effective_no_llm,
    )

    typer.echo(str(Path(out) / "run_result.json"))
    typer.echo(
        f"{result.metric_verdict.metric.name}: "
        f"{len(result.metric_verdict.asset_verdicts)} candidate verdict(s)"
    )


@app.command()
def report(
    record: Path = typer.Option(
        ...,
        "--record",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to run_result.json.",
    ),
    out: Path = typer.Option(
        ..., "--out", file_okay=False, dir_okay=True, help="Report output directory."
    ),
) -> None:
    """Render an HTML report from a saved run_result.json."""
    run_result = _load_run_result(record)
    out_dir = ensure_out_dir(out)

    try:
        from metriccourt.report.html import render_html_report
    except ImportError:
        LOGGER.info("report layer not installed; writing minimal fallback report")
        report_path = _render_fallback_html_report(run_result, out_dir)
    else:
        report_path = render_html_report(run_result, out_dir)

    typer.echo(str(report_path))


@app.command()
def writeback(
    record: Path = typer.Option(
        ...,
        "--record",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to run_result.json.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Print intended write-back targets without mutating DataHub.",
    ),
) -> None:
    """Write a saved MetricCourt verdict record back to DataHub."""
    run_result = _load_run_result(record)

    try:
        from metriccourt.datahub.writeback import DataHubWriteback
    except ImportError:
        if dry_run:
            _echo_dry_run_summary(run_result)
            return
        typer.echo("The DataHub write-back layer is not installed.", err=True)
        raise typer.Exit(code=1)

    try:
        writer = DataHubWriteback()
    except TypeError:
        writer = DataHubWriteback(datahub_url=None)  # type: ignore[call-arg]

    result = writer.write_verdict(
        run_result.metric_verdict, run_result.run_id, dry_run=dry_run
    )
    if not dry_run and result is not None:
        updated = run_result.model_copy(update={"datahub_writeback": result})
        record.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(str(record))


@app.command("scan-repo")
def scan_repo(
    config: Path = typer.Option(
        ...,
        "--config",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="MetricCourt YAML configuration.",
    ),
    repo: Path = typer.Option(
        ...,
        "--repo",
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="Repository directory to scan.",
    ),
    metric: str = typer.Option(..., "--metric", help="Metric name to scan for."),
    out: Path = typer.Option(
        ..., "--out", file_okay=False, dir_okay=True, help="Scan output directory."
    ),
) -> None:
    """Offline scan of a repository for SQL files mentioning a metric."""
    out_dir = ensure_out_dir(out)
    metric_key = metric.lower()

    candidates: list[dict[str, Any]] = []
    for sql_file in sorted(repo.rglob("*.sql")):
        try:
            text = sql_file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = sql_file.read_text(errors="ignore")

        haystack = f"{sql_file.stem}\n{text}".lower()
        if metric_key not in haystack:
            continue

        candidates.append(
            {"path": str(sql_file.relative_to(repo)), "name": sql_file.stem}
        )

    record = {
        "metric": metric,
        "config": str(config),
        "repo": str(repo),
        "candidate_sql_files": candidates,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    record_path = out_dir / "scan_result.json"
    record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    typer.echo(str(record_path))


def _load_run_result(path: Path) -> RunResult:
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))


def _echo_dry_run_summary(run_result: RunResult) -> None:
    typer.echo("Dry run: DataHub write-back layer not installed; nothing written.")
    typer.echo(f"Metric: {run_result.metric_verdict.metric.name}")
    typer.echo(f"Run id: {run_result.run_id}")
    for verdict in run_result.metric_verdict.asset_verdicts:
        target = verdict.asset.datahub_urn or verdict.asset.asset_id
        typer.echo(f"- {target}: {verdict.status} ({len(verdict.findings)} findings)")


def _render_fallback_html_report(run_result: RunResult, out_dir: Path) -> Path:
    """Minimal report used only when the report layer is not installed."""
    esc = html_module.escape
    metric_name = run_result.metric_verdict.metric.name

    rows = []
    for verdict in run_result.metric_verdict.asset_verdicts:
        rows.append(
            "<tr>"
            f"<td>{esc(verdict.asset.name)}</td>"
            f"<td>{esc(str(verdict.status))}</td>"
            f"<td>{len(verdict.findings)}</td>"
            f"<td>{esc(verdict.unknown_reason or '')}</td>"
            "</tr>"
        )

    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>MetricCourt verdict: {esc(metric_name)}</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ border: 1px solid #ddd; padding: 0.5rem; text-align: left; }}
    th {{ background: #f4f4f4; }}
    pre {{ white-space: pre-wrap; background: #f8f8f8; padding: 1rem; }}
  </style>
</head>
<body>
  <h1>MetricCourt verdict: {esc(metric_name)}</h1>
  <p>Run id: <code>{esc(run_result.run_id)}</code></p>
  <table>
    <thead>
      <tr><th>Asset</th><th>Status</th><th>Findings</th><th>Unknown reason</th></tr>
    </thead>
    <tbody>
      {''.join(rows)}
    </tbody>
  </table>
  <h2>Canonical definition</h2>
  <pre>{esc(run_result.metric_verdict.canonical_definition_markdown)}</pre>
</body>
</html>
"""
    path = out_dir / "index.html"
    path.write_text(document, encoding="utf-8")
    return path


if __name__ == "__main__":
    app()
