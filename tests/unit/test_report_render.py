"""WP-16 acceptance: golden snapshot for the self-contained HTML verdict report.

Checks (per PACKETS.md):
- golden snapshot with ``generated_at`` frozen;
- no external asset references (``src="http`` / ``href="http`` except github.com);
- every ``AssetVerdict`` appears;
- UNKNOWN assets render their ``unknown_reason``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re

from metriccourt.domain import (
    AgentResult,
    AssetVerdict,
    DataHubWritebackResult,
    DiffFinding,
    ExecutionSample,
    LineageInfo,
    MetricAsset,
    MetricSpec,
    MetricVerdict,
    Pattern,
    ReasonCode,
    RunResult,
    SqlSemantics,
    VerdictStatus,
)
from metriccourt.report.html import render_html_report, write_run_result_json


def _asset(
    asset_id: str,
    name: str,
    compiled_sql: str,
    *,
    dbt_unique_id: str | None = None,
) -> MetricAsset:
    return MetricAsset(
        asset_id=asset_id,
        name=name,
        datahub_urn=f"urn:li:dataset:(urn:li:dataPlatform:dbt,{asset_id},PROD)",
        dbt_unique_id=dbt_unique_id or f"model.metriccourt.{name}",
        sql_path=f"models/marts/{name}.sql",
        compiled_sql=compiled_sql,
        dialect="postgres",
        lineage=LineageInfo(
            direct_upstreams=("stg_orders",),
            leaf_sources=("raw.orders",),
            datahub_upstreams=("urn:li:dataset:(urn:li:dataPlatform:postgres,raw.orders,PROD)",),
        ),
        meta={},
    )


def _run_result() -> RunResult:
    canonical_sql = """
select
  sum(net_amount) as revenue
from raw.orders
where is_test_account = false
  and deleted_at is null
""".strip()

    canonical_asset = _asset(
        "mart.revenue_canonical",
        "revenue_canonical",
        canonical_sql,
        dbt_unique_id="model.metriccourt.revenue_canonical",
    )

    conforming_asset = _asset(
        "mart.revenue_copy",
        "revenue_copy",
        canonical_sql,
    )

    divergent_sql = """
select
  sum(net_amount) as revenue
from raw.orders
where deleted_at is null
""".strip()
    divergent_asset = _asset(
        "mart.revenue_missing_filter",
        "revenue_missing_filter",
        divergent_sql,
    )

    unknown_asset = _asset(
        "mart.revenue_unparseable",
        "revenue_unparseable",
        "select {{ definitely_not_compiled }}",
    )

    canonical_semantics = SqlSemantics(
        asset=canonical_asset,
        parse_ok=True,
        parse_error=None,
        normalized_sql=(
            "SELECT SUM(net_amount) AS revenue FROM raw.orders "
            "WHERE is_test_account = FALSE AND deleted_at IS NULL"
        ),
        source_tables=("raw.orders",),
        table_aliases={},
        joins=(),
        filters=(),
        aggregates=(),
        time_dimensions=(),
        group_by_keys=(),
        select_aliases=("revenue",),
    )

    finding = DiffFinding(
        finding_id="finding-p1-filter-missing",
        pattern=Pattern.P1_FILTER,
        reason_code=ReasonCode.P1_FILTER_MISSING,
        severity="high",
        confidence="proven",
        canonical_asset_id=canonical_asset.asset_id,
        candidate_asset_id=divergent_asset.asset_id,
        canonical_fragment="is_test_account = false",
        candidate_fragment=None,
        canonical_lines=(4, 4),
        candidate_lines=None,
        details={"concept": "test_account"},
        deterministic_summary="Candidate omits the required test-account exclusion filter.",
        narration="The canonical SQL excludes test accounts, but the candidate does not.",
    )

    return RunResult(
        run_id="run-report-unit-001",
        metric_verdict=MetricVerdict(
            metric=MetricSpec(
                name="revenue",
                owner="finance@example.com",
                canonical_asset_name=canonical_asset.name,
                canonical_dbt_unique_id=canonical_asset.dbt_unique_id,
                grain="day",
                required_filter_concepts=("test_account", "soft_delete"),
                source_assets=("raw.orders",),
            ),
            canonical_asset=canonical_asset,
            canonical_semantics=canonical_semantics,
            asset_verdicts=(
                AssetVerdict(
                    asset=conforming_asset,
                    status=VerdictStatus.CONFORMING,
                    findings=(),
                ),
                AssetVerdict(
                    asset=divergent_asset,
                    status=VerdictStatus.DIVERGENT,
                    findings=(finding,),
                ),
                AssetVerdict(
                    asset=unknown_asset,
                    status=VerdictStatus.UNKNOWN,
                    findings=(),
                    unknown_reason="Unable to parse candidate SQL deterministically.",
                ),
            ),
            canonical_definition_markdown="# Revenue\nNet revenue after required exclusions.",
            canonical_sql=canonical_sql,
        ),
        execution_samples=(
            ExecutionSample(
                asset_id=canonical_asset.asset_id,
                columns=("revenue",),
                rows=((1000,),),
                delta_vs_canonical="baseline",
            ),
            ExecutionSample(
                asset_id=divergent_asset.asset_id,
                columns=("revenue",),
                rows=((1200,),),
                delta_vs_canonical="+20.0%",
            ),
        ),
        datahub_writeback=DataHubWritebackResult(
            attempted=True,
            glossary_term_urn="urn:li:glossaryTerm:metric.revenue",
            canonical_tag_urn="urn:li:tag:MetricCourtCanonical",
            nonconforming_tag_urn="urn:li:tag:MetricCourtNonconforming",
            updated_asset_urns=(canonical_asset.datahub_urn, divergent_asset.datahub_urn),
            errors=(),
        ),
        analytics_agent=AgentResult(
            attempted=True,
            skipped_reason=None,
            question="Why did revenue diverge?",
            command=("metriccourt", "ask", "revenue"),
            stdout="The candidate is missing the test-account exclusion filter.",
            stderr="",
            expected_mentions_hit=("test-account exclusion",),
        ),
        llm_used=False,
        generated_at=datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
    )


def test_render_html_report_snapshot_and_receipts(tmp_path):
    run_result = _run_result()

    html_path = render_html_report(run_result, tmp_path)
    json_path = write_run_result_json(run_result, tmp_path)

    assert html_path == tmp_path / "index.html"
    assert json_path == tmp_path / "run_result.json"
    assert html_path.exists()
    assert json_path.exists()

    html = html_path.read_text(encoding="utf-8")

    golden_needles = (
        "MetricCourt — In re:",
        "<em>revenue</em>",
        "run-report-unit-001",
        "2025-01-02T03:04:05+00:00",
        "CONFORMING",
        "DIVERGENT",
        "UNKNOWN",
        "P1_FILTER_MISSING",
        "Candidate omits the required test-account exclusion filter.",
        "Seed-verified evidence",
        "verified against the seeded warehouse in CI, not re-executed at render time",
        "DataHub write-back receipt",
        "urn:li:glossaryTerm:metric.revenue",
        "Analytics Agent loop",
        "Known limits",
    )
    for needle in golden_needles:
        assert needle in html, f"missing golden needle: {needle!r}"

    # Zero external asset references (github.com repo link is allowed).
    assert re.search(r'src="http|href="http(?!s?://github\.com/)', html) is None

    # Every AssetVerdict must appear.
    for verdict in run_result.metric_verdict.asset_verdicts:
        assert verdict.asset.asset_id in html
        assert verdict.asset.name in html
        assert verdict.asset.datahub_urn in html

    # UNKNOWN assets must render their unknown_reason.
    unknown_verdicts = [
        verdict
        for verdict in run_result.metric_verdict.asset_verdicts
        if verdict.status == VerdictStatus.UNKNOWN
    ]
    assert unknown_verdicts
    for verdict in unknown_verdicts:
        assert verdict.unknown_reason
        assert verdict.unknown_reason in html

    serialized = json.loads(json_path.read_text(encoding="utf-8"))
    assert serialized["run_id"] == "run-report-unit-001"
    assert serialized["generated_at"] == "2025-01-02T03:04:05Z"


def test_report_has_no_javascript_and_inline_css_only(tmp_path):
    run_result = _run_result()
    html = render_html_report(run_result, tmp_path).read_text(encoding="utf-8")

    assert "<script" not in html
    assert '<link rel="stylesheet"' not in html
    assert "@import" not in html
    assert "url(" not in html.lower().replace("data:", "")  # no asset-by-URL
    assert "<style>" in html


def test_render_without_optional_sections(tmp_path):
    base = _run_result()
    stripped = base.model_copy(
        update={
            "datahub_writeback": None,
            "analytics_agent": None,
            "execution_samples": (),
        }
    )

    html = render_html_report(stripped, tmp_path).read_text(encoding="utf-8")

    assert "Analytics Agent loop" not in html
    assert "No DataHub write-back result was attached" in html
    assert "No execution samples were recorded" in html
