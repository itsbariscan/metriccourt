"""Self-contained HTML verdict report renderer for MetricCourt."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
import difflib
import html as html_lib
import importlib.metadata
import json
import platform
import re
import shlex
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from metriccourt.domain import (
    AgentResult,
    AssetVerdict,
    DiffFinding,
    ExecutionSample,
    Pattern,
    ReasonCode,
    RunResult,
    VerdictStatus,
)

DEFAULT_KNOWN_LIMITS_TEXT = """MetricCourt proves only the deterministic SQL-semantic divergence patterns it knows about today: P1 filter, P2 join-grain, P3 time-window, P4 aggregation, and P5 source-table differences.
UNKNOWN means MetricCourt could not decide from deterministic evidence. It is not a guess.
Execution samples shown in this report are captured from the run result and verified against the seeded warehouse in CI; the renderer does not re-execute SQL.
DataHub write-back receipts are reported as recorded by the run result; the renderer does not contact DataHub."""

DEFAULT_REPO_URL = "https://github.com/itsbariscan/metriccourt"

_PATTERN_LABELS: dict[str, tuple[str, str]] = {
    Pattern.P1_FILTER.value: ("P1", "Filter difference"),
    Pattern.P2_JOIN_GRAIN.value: ("P2", "Join-grain difference"),
    Pattern.P3_TIME_WINDOW.value: ("P3", "Time-window difference"),
    Pattern.P4_AGGREGATION.value: ("P4", "Aggregation difference"),
    Pattern.P5_SOURCE_TABLE.value: ("P5", "Source-table difference"),
}


def render_html_report(run_result: RunResult, out_dir: Path) -> Path:
    """Render ``run_result`` to a self-contained ``index.html`` report.

    CSS is read from ``assets/court.css`` and inlined into the document. The
    rendered HTML intentionally has no JavaScript and no external asset
    references, so it can be opened directly from ``file://``.
    """

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    env = _build_environment()
    template = env.get_template("verdict.html.j2")
    rendered = template.render(**_build_template_context(run_result))
    if not rendered.endswith("\n"):
        rendered += "\n"

    out_path = out_dir / "index.html"
    out_path.write_text(rendered, encoding="utf-8")
    return out_path


def write_run_result_json(run_result: RunResult, out_dir: Path) -> Path:
    """Write the immutable run result next to the report as ``run_result.json``."""

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = run_result.model_dump(mode="json")
    out_path = out_dir / "run_result.json"
    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return out_path


def _build_environment() -> Environment:
    report_dir = Path(__file__).resolve().parent
    return Environment(
        loader=FileSystemLoader(str(report_dir / "templates")),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _build_template_context(run_result: RunResult) -> dict[str, Any]:
    metric_verdict = run_result.metric_verdict
    metric = metric_verdict.metric
    canonical_asset = metric_verdict.canonical_asset
    datahub_view = _datahub_view(run_result.datahub_writeback)

    status_counts = Counter(_enum_value(verdict.status) for verdict in metric_verdict.asset_verdicts)
    for status in VerdictStatus:
        status_counts.setdefault(status.value, 0)

    pattern_counts_raw = Counter(
        _enum_value(finding.pattern)
        for verdict in metric_verdict.asset_verdicts
        for finding in verdict.findings
    )

    status_cards = [
        {
            "status": status.value,
            "label": status.value.upper(),
            "count": status_counts[status.value],
        }
        for status in (
            VerdictStatus.CONFORMING,
            VerdictStatus.DIVERGENT,
            VerdictStatus.UNKNOWN,
        )
    ]

    pattern_counts = []
    for pattern in Pattern:
        short, label = _PATTERN_LABELS[pattern.value]
        pattern_counts.append(
            {
                "pattern": pattern.value,
                "short": short,
                "label": label,
                "count": pattern_counts_raw[pattern.value],
            }
        )

    canonical_sql = (
        metric_verdict.canonical_sql
        or metric_verdict.canonical_semantics.normalized_sql
        or canonical_asset.compiled_sql
    )

    source_assets = _as_list(metric.source_assets)
    if not source_assets:
        source_assets = _as_list(metric_verdict.canonical_semantics.source_tables)
    if not source_assets:
        source_assets = _as_list(canonical_asset.lineage.leaf_sources)

    canonical_view = {
        "name": canonical_asset.name,
        "asset_id": canonical_asset.asset_id,
        "datahub_urn": canonical_asset.datahub_urn or "",
        "dbt_unique_id": canonical_asset.dbt_unique_id or "",
        "sql_path": canonical_asset.sql_path or "",
        "owner": metric.owner or "",
        "grain": metric.grain or "",
        "required_filters": _as_list(metric.required_filter_concepts),
        "source_assets": source_assets,
        "glossary_term_urn": datahub_view["glossary_term_urn"] or "not written",
        "pretty_sql": _pretty_sql(canonical_sql, canonical_asset.dialect),
        "definition_html": _markdownish_to_html(metric_verdict.canonical_definition_markdown),
    }

    asset_cards = [
        _asset_verdict_view(
            verdict=verdict,
            canonical_sql=canonical_sql,
            index=index,
        )
        for index, verdict in enumerate(metric_verdict.asset_verdicts, start=1)
    ]

    reason_columns = [
        {
            "code": reason_code.value,
            "label": _humanize_code(reason_code.value),
        }
        for reason_code in ReasonCode
    ]

    matrix_rows = []
    for card in asset_cards:
        matrix_rows.append(
            {
                "name": card["name"],
                "asset_id": card["asset_id"],
                "status": card["status"],
                "status_label": card["status_label"],
                "unknown_reason": card["unknown_reason"],
                "cells": [
                    {
                        "code": column["code"],
                        "count": card["reason_code_counts"].get(column["code"], 0),
                        "present": card["reason_code_counts"].get(column["code"], 0) > 0,
                    }
                    for column in reason_columns
                ],
            }
        )

    known_limits_text = (
        _meta_lookup(run_result, "known_limits_text", "known_limits")
        or DEFAULT_KNOWN_LIMITS_TEXT
    )
    repo_url = _meta_lookup(run_result, "repo_url", "repository_url") or DEFAULT_REPO_URL

    return {
        "title": f"MetricCourt — In re: {metric.name}",
        "court_css": _read_court_css(),
        "run_id": run_result.run_id,
        "generated_at": _format_datetime(run_result.generated_at),
        "generated_at_display": _format_datetime_display(run_result.generated_at),
        "metric": {
            "name": metric.name,
            "owner": metric.owner or "",
        },
        "docket": {
            "mode": _meta_lookup(run_result, "mode", "run_mode") or "deterministic",
            "llm": "on" if run_result.llm_used else "off",
            "datahub_url": _meta_lookup(run_result, "datahub_url", "datahub_base_url", "datahub_server")
            or "",
            "manifest_path": _meta_lookup(run_result, "manifest_path", "dbt_manifest_path") or "",
        },
        "summary": {
            "status_cards": status_cards,
            "pattern_counts": pattern_counts,
            "asset_count": len(metric_verdict.asset_verdicts),
        },
        "canonical": canonical_view,
        "assets": asset_cards,
        "reason_columns": reason_columns,
        "matrix_rows": matrix_rows,
        "samples": _execution_sample_views(
            samples=run_result.execution_samples,
            canonical_asset_id=canonical_asset.asset_id,
            canonical_asset_name=canonical_asset.name,
            asset_verdicts=metric_verdict.asset_verdicts,
        ),
        "datahub_writeback": datahub_view,
        "analytics_agent": _agent_view(run_result.analytics_agent),
        "real_repo_coda": _meta_lookup(run_result, "real_repo_coda", "real_repo_note"),
        "known_limits_text": known_limits_text,
        "tool_versions": _tool_versions(),
        "repo_link": {
            "text": repo_url,
            "href": _safe_github_href(repo_url),
        },
    }


def _asset_verdict_view(
    *,
    verdict: AssetVerdict,
    canonical_sql: str,
    index: int,
) -> dict[str, Any]:
    status = _enum_value(verdict.status)
    reason_code_counts = Counter(_enum_value(finding.reason_code) for finding in verdict.findings)
    pattern_code_counts = Counter(_enum_value(finding.pattern) for finding in verdict.findings)

    findings = [
        _finding_view(
            finding=finding,
            canonical_sql=canonical_sql,
            candidate_sql=verdict.asset.compiled_sql,
        )
        for finding in verdict.findings
    ]

    if findings:
        deterministic_summary = " ".join(finding["deterministic_summary"] for finding in findings)
    elif status == VerdictStatus.CONFORMING.value:
        deterministic_summary = "No deterministic divergence finding was proven."
    elif status == VerdictStatus.UNKNOWN.value:
        deterministic_summary = "MetricCourt could not decide from deterministic evidence."
    else:
        deterministic_summary = "No deterministic summary was recorded."

    return {
        "id": f"asset-{index}-{_slug(verdict.asset.asset_id or verdict.asset.name)}",
        "name": verdict.asset.name,
        "asset_id": verdict.asset.asset_id,
        "urn": verdict.asset.datahub_urn or "",
        "dbt_unique_id": verdict.asset.dbt_unique_id or "",
        "sql_path": verdict.asset.sql_path or "",
        "status": status,
        "status_label": status.upper(),
        "reason_codes": sorted(reason_code_counts),
        "reason_code_counts": dict(reason_code_counts),
        "pattern_codes": sorted(pattern_code_counts),
        "findings": findings,
        "unknown_reason": verdict.unknown_reason,
        "deterministic_summary": deterministic_summary,
        "original_sql_html": _escape_pre(verdict.asset.compiled_sql),
    }


def _finding_view(
    *,
    finding: DiffFinding,
    canonical_sql: str,
    candidate_sql: str,
) -> dict[str, Any]:
    pattern_value = _enum_value(finding.pattern)
    pattern_short, pattern_label = _PATTERN_LABELS.get(
        pattern_value,
        (pattern_value.split("_", 1)[0], _humanize_code(pattern_value)),
    )

    canonical_fragment = finding.canonical_fragment
    candidate_fragment = finding.candidate_fragment

    return {
        "finding_id": finding.finding_id,
        "pattern": pattern_value,
        "pattern_short": pattern_short,
        "pattern_label": pattern_label,
        "reason_code": _enum_value(finding.reason_code),
        "reason_label": _humanize_code(_enum_value(finding.reason_code)),
        "severity": finding.severity,
        "confidence": finding.confidence,
        "deterministic_summary": finding.deterministic_summary,
        "deterministic_summary_html": _inline_code(finding.deterministic_summary),
        "narration": finding.narration,
        "canonical_fragment_html": _highlight_diff_fragment(canonical_fragment, candidate_fragment),
        "candidate_fragment_html": _highlight_diff_fragment(candidate_fragment, canonical_fragment),
        "canonical_original_html": _highlight_substring(canonical_sql, canonical_fragment),
        "candidate_original_html": _highlight_substring(candidate_sql, candidate_fragment),
        "canonical_lines": _format_line_range(finding.canonical_lines),
        "candidate_lines": _format_line_range(finding.candidate_lines),
        "details": _details_pairs(finding.details),
    }


def _execution_sample_views(
    *,
    samples: tuple[ExecutionSample, ...],
    canonical_asset_id: str,
    canonical_asset_name: str,
    asset_verdicts: tuple[AssetVerdict, ...],
) -> list[dict[str, Any]]:
    asset_names: dict[str, str] = {canonical_asset_id: canonical_asset_name}
    for verdict in asset_verdicts:
        asset_names[verdict.asset.asset_id] = verdict.asset.name
        if verdict.asset.dbt_unique_id:
            asset_names[verdict.asset.dbt_unique_id] = verdict.asset.name
        if verdict.asset.datahub_urn:
            asset_names[verdict.asset.datahub_urn] = verdict.asset.name

    canonical_sample = next((sample for sample in samples if sample.asset_id == canonical_asset_id), None)
    canonical_headline = _headline_from_sample(canonical_sample) if canonical_sample else None

    views: list[dict[str, Any]] = []
    for sample in samples:
        columns = [str(column) for column in sample.columns]
        raw_rows = list(sample.rows)
        max_cols = max((len(row) if isinstance(row, (list, tuple)) else 1 for row in raw_rows), default=0)
        while len(columns) < max_cols:
            columns.append(f"col_{len(columns) + 1}")

        shown_rows = [
            [_format_cell(cell) for cell in (row if isinstance(row, (list, tuple)) else (row,))]
            for row in raw_rows[:25]
        ]

        headline = _headline_from_sample(sample)
        if sample.asset_id == canonical_asset_id:
            canonical_value = headline["value"]
            delta = sample.delta_vs_canonical or "baseline"
        else:
            canonical_value = canonical_headline["value"] if canonical_headline else "not recorded"
            delta = sample.delta_vs_canonical or "not reported"

        views.append(
            {
                "asset_id": sample.asset_id,
                "asset_name": asset_names.get(sample.asset_id, sample.asset_id),
                "columns": columns,
                "rows": shown_rows,
                "row_count": len(raw_rows),
                "shown_row_count": len(shown_rows),
                "headline_column": headline["column"],
                "headline_value": headline["value"],
                "canonical_value": canonical_value,
                "delta_vs_canonical": delta,
                "error": sample.error,
            }
        )

    return views


def _datahub_view(result: Any) -> dict[str, Any]:
    if result is None:
        return {
            "present": False,
            "attempted": False,
            "glossary_term_urn": None,
            "canonical_tag_urn": None,
            "nonconforming_tag_urn": None,
            "updated_asset_urns": [],
            "errors": [],
        }

    return {
        "present": True,
        "attempted": bool(result.attempted),
        "glossary_term_urn": result.glossary_term_urn,
        "canonical_tag_urn": result.canonical_tag_urn,
        "nonconforming_tag_urn": result.nonconforming_tag_urn,
        "updated_asset_urns": list(result.updated_asset_urns),
        "errors": list(result.errors),
    }


def _agent_view(agent: AgentResult | None) -> dict[str, Any] | None:
    if agent is None:
        return None

    try:
        command = shlex.join(list(agent.command)) if agent.command else "not recorded"
    except Exception:
        command = " ".join(str(part) for part in agent.command) if agent.command else "not recorded"

    return {
        "attempted": agent.attempted,
        "skipped_reason": agent.skipped_reason,
        "question": agent.question or "not recorded",
        "command": command,
        "answer": agent.stdout.strip() or "(empty stdout)",
        "stderr": agent.stderr.strip(),
        "expected_mentions_hit": list(agent.expected_mentions_hit),
        "context_scores": _extract_context_scores(agent),
    }


def _extract_context_scores(agent: AgentResult) -> list[dict[str, str]]:
    """Best-effort extraction for agent stdout that happens to be JSON."""

    raw = agent.stdout.strip()
    if not raw:
        return []

    payload: Any
    try:
        payload = json.loads(raw)
    except Exception:
        return []

    if not isinstance(payload, dict):
        return []

    scores = (
        payload.get("context_scores")
        or payload.get("contextScores")
        or payload.get("retrieval_context_scores")
        or payload.get("retrievalContextScores")
    )
    if scores is None:
        return []

    if isinstance(scores, dict):
        return [
            {"name": str(name), "score": _format_cell(score)}
            for name, score in scores.items()
        ]

    if isinstance(scores, list):
        extracted: list[dict[str, str]] = []
        for index, item in enumerate(scores, start=1):
            if isinstance(item, dict):
                name = (
                    item.get("name")
                    or item.get("asset")
                    or item.get("document")
                    or item.get("id")
                    or f"context_{index}"
                )
                score = (
                    item.get("score")
                    or item.get("relevance")
                    or item.get("similarity")
                    or item.get("value")
                    or ""
                )
                extracted.append({"name": str(name), "score": _format_cell(score)})
            else:
                extracted.append({"name": f"context_{index}", "score": _format_cell(item)})
        return extracted

    return []


def _read_court_css() -> str:
    css_path = Path(__file__).resolve().parent / "assets" / "court.css"
    return css_path.read_text(encoding="utf-8")


def _pretty_sql(sql: str, dialect: str | None) -> str:
    sql = (sql or "").strip()
    if not sql:
        return ""

    try:
        import sqlglot

        return sqlglot.transpile(sql, read=dialect or None, pretty=True)[0].strip()
    except Exception:
        return sql


def _highlight_diff_fragment(text: str | None, peer: str | None) -> Markup:
    if text is None or text == "":
        return Markup('<span class="not-present">not present</span>')

    peer = peer or ""
    if text == peer:
        return Markup(html_lib.escape(text))

    matcher = difflib.SequenceMatcher(None, text, peer)
    parts: list[str] = []
    for tag, start, end, _peer_start, _peer_end in matcher.get_opcodes():
        fragment = html_lib.escape(text[start:end])
        if not fragment:
            continue
        if tag == "equal":
            parts.append(fragment)
        else:
            parts.append(f'<mark class="diff-highlight">{fragment}</mark>')
    return Markup("".join(parts))


def _highlight_substring(source: str | None, fragment: str | None) -> Markup:
    source = source or ""
    if not source:
        return Markup('<span class="not-present">not present</span>')

    if not fragment:
        return _escape_pre(source)

    needle = fragment.strip()
    if not needle:
        return _escape_pre(source)

    index = source.find(needle)
    length = len(needle)

    if index < 0:
        folded_source = source.casefold()
        folded_needle = needle.casefold()
        index = folded_source.find(folded_needle)
        length = len(needle)

    if index < 0:
        token_pattern = r"[A-Za-z_][A-Za-z0-9_.$]*|'[^']{1,120}'|\"[^\"]{1,120}\"|\d+(?:\.\d+)?"
        tokens = sorted(set(re.findall(token_pattern, needle)), key=len, reverse=True)
        folded_source = source.casefold()
        for token in tokens:
            comparable = token.strip("'\"")
            if len(comparable) < 4:
                continue
            index = folded_source.find(token.casefold())
            if index >= 0:
                length = len(token)
                break

    if index < 0:
        return _escape_pre(source)

    before = html_lib.escape(source[:index])
    match = html_lib.escape(source[index : index + length])
    after = html_lib.escape(source[index + length :])
    return Markup(f'{before}<mark class="diff-highlight original">{match}</mark>{after}')


def _escape_pre(text: str | None) -> Markup:
    return Markup(html_lib.escape(text or ""))


def _inline_code(text: str | None) -> Markup:
    """Render the rule engines' `backticked` SQL spans as real code.

    The diff engine writes its claims in light markdown ("Candidate is missing
    the canonical filter `x = 1`"). Printing those backticks literally is the
    tell that nobody looked at the rendered page.
    """
    escaped = html_lib.escape(text or "")
    return Markup(re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped))


def _markdownish_to_html(markdown: str | None) -> Markup:
    text = (markdown or "").strip()
    if not text:
        return Markup('<p class="muted">No canonical definition markdown was provided.</p>')

    parts: list[str] = []
    paragraph: list[str] = []
    code_lines: list[str] = []
    in_code = False
    in_ul = False

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            parts.append("<p>" + "<br>".join(html_lib.escape(line) for line in paragraph) + "</p>")
            paragraph = []

    def close_ul() -> None:
        nonlocal in_ul
        if in_ul:
            parts.append("</ul>")
            in_ul = False

    for raw_line in text.splitlines():
        line = raw_line.rstrip()

        if line.strip().startswith("```"):
            if in_code:
                parts.append(
                    '<pre class="definition-code"><code>'
                    + html_lib.escape("\n".join(code_lines))
                    + "</code></pre>"
                )
                code_lines = []
                in_code = False
            else:
                flush_paragraph()
                close_ul()
                in_code = True
                code_lines = []
            continue

        if in_code:
            code_lines.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            close_ul()
            continue

        if stripped.startswith("#"):
            flush_paragraph()
            close_ul()
            heading_text = stripped.lstrip("#").strip()
            level = min(max(len(stripped) - len(stripped.lstrip("#")), 3), 4)
            parts.append(f"<h{level}>{html_lib.escape(heading_text)}</h{level}>")
            continue

        if stripped.startswith(("- ", "* ")):
            flush_paragraph()
            if not in_ul:
                parts.append("<ul>")
                in_ul = True
            parts.append(f"<li>{html_lib.escape(stripped[2:].strip())}</li>")
            continue

        close_ul()
        paragraph.append(line)

    if in_code:
        parts.append(
            '<pre class="definition-code"><code>'
            + html_lib.escape("\n".join(code_lines))
            + "</code></pre>"
        )
    flush_paragraph()
    close_ul()

    return Markup("\n".join(parts))


def _details_pairs(details: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"key": str(key), "value": _format_detail(value)}
        for key, value in sorted((details or {}).items(), key=lambda item: str(item[0]))
    ]


def _format_detail(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return str(value)


def _headline_from_sample(sample: ExecutionSample | None) -> dict[str, str]:
    if sample is None:
        return {"column": "not recorded", "value": "not recorded"}

    if sample.error:
        return {"column": "error", "value": sample.error}

    if not sample.rows:
        return {"column": "no rows", "value": "no rows"}

    first_row = sample.rows[0]
    values = list(first_row if isinstance(first_row, (list, tuple)) else (first_row,))
    columns = [str(column) for column in sample.columns]

    numeric_index = next(
        (index for index, value in enumerate(values) if _is_numeric(value)),
        None,
    )
    index = numeric_index if numeric_index is not None else 0

    column = columns[index] if index < len(columns) else f"col_{index + 1}"
    value = values[index] if index < len(values) else None
    return {"column": column, "value": _format_cell(value)}


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _format_cell(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list, tuple)):
        try:
            return json.dumps(value, ensure_ascii=False, default=str)
        except Exception:
            return str(value)
    return str(value)


def _format_line_range(lines: tuple[int, int] | None) -> str:
    """Human line reference, or "" when the fragment has no location.

    Empty on purpose: the template omits the parenthetical entirely rather than
    printing a placeholder next to every absent fragment.
    """
    if not lines:
        return ""
    start, end = lines
    if start == end:
        return f"line {start}"
    return f"lines {start}–{end}"


def _format_datetime(value: datetime) -> str:
    """Machine-precise stamp — goes in the <time datetime="…"> attribute."""
    return value.isoformat()


def _format_datetime_display(value: datetime) -> str:
    """Reading stamp for the docket line: minutes, not microseconds."""
    stamped = value.strftime("%Y-%m-%d %H:%M")
    return f"{stamped} UTC" if value.utcoffset() in (None, timedelta(0)) else stamped


def _tool_versions() -> list[dict[str, str]]:
    packages = ["pydantic", "jinja2", "sqlglot", "typer"]
    versions = [{"name": "python", "version": platform.python_version()}]
    for package in packages:
        try:
            version = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            version = "not installed"
        versions.append({"name": package, "version": version})
    return versions


def _meta_lookup(run_result: RunResult, *keys: str) -> str | None:
    wanted = {_normalize_key(key) for key in keys}
    meta_sources: list[dict[str, Any]] = []

    canonical_meta = run_result.metric_verdict.canonical_asset.meta
    if isinstance(canonical_meta, dict):
        meta_sources.append(canonical_meta)

    for verdict in run_result.metric_verdict.asset_verdicts:
        if isinstance(verdict.asset.meta, dict):
            meta_sources.append(verdict.asset.meta)

    for meta in meta_sources:
        for key, value in meta.items():
            if _normalize_key(str(key)) in wanted:
                coerced = _string_or_none(value)
                if coerced:
                    return coerced
    return None


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, (list, tuple, set)):
        if not value:
            return None
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict):
        if not value:
            return None
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return str(value)


def _safe_github_href(url: str) -> str:
    if re.match(r"^https?://github\.com/", url):
        return url
    return DEFAULT_REPO_URL


def _normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", key.casefold())


def _humanize_code(code: str) -> str:
    return code.replace("_", " ").replace("-", " ").title()


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    return [str(item) for item in value if item is not None and str(item) != ""]


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value))


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value).strip("-")
    return slug or "asset"


__all__ = ["render_html_report", "write_run_result_json"]
