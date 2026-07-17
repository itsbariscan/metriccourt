"""WP-02: round-trip serialization, enum stringification, and frozenness."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import TypeAdapter, ValidationError

from metriccourt.domain import (
    AgentResult,
    AggregateFact,
    AssetVerdict,
    DataHubWritebackResult,
    DiffFinding,
    ExecutionSample,
    JoinFact,
    LineageInfo,
    MetricAsset,
    MetricSpec,
    MetricVerdict,
    Pattern,
    PredicateFact,
    ReasonCode,
    RunResult,
    SqlSemantics,
    TimeFact,
    VerdictStatus,
)


def _build_fully_populated_run_result() -> RunResult:
    where_filter = PredicateFact(
        key="o.is_deleted = false",
        concept="soft_delete",
        clause="where",
        raw_sql="o.is_deleted = false",
    )
    boundary_filter = PredicateFact(
        key="o.created_at >= timestamp '2024-01-01'",
        concept=None,
        clause="where",
        raw_sql="o.created_at >= timestamp '2024-01-01'",
    )
    join_filter = PredicateFact(
        key="u.is_test_account = false",
        concept="test_account",
        clause="join_on",
        raw_sql="u.is_test_account = false",
    )
    having_filter = PredicateFact(
        key="sum(o.net_amount) > 0",
        concept="status",
        clause="having",
        raw_sql="sum(o.net_amount) > 0",
    )
    aggregate_filter = PredicateFact(
        key="o.refunded_at is null",
        concept="refund",
        clause="aggregate_filter",
        raw_sql="o.refunded_at is null",
    )

    join = JoinFact(
        key="inner:o.user_id=u.id",
        join_type="inner",
        left_ref="o.user_id",
        right_ref="u.id",
        condition_keys=(join_filter.key,),
        cardinality="many_to_one",
        raw_sql="join analytics.users u on o.user_id = u.id and u.is_test_account = false",
    )

    aggregate = AggregateFact(
        key="sum:distinct=false:expr=o.net_amount",
        function="sum",
        distinct=False,
        expression_key="o.net_amount",
        expression_raw_sql="o.net_amount",
        output_alias="revenue",
        filter_predicates=(aggregate_filter,),
    )

    time_fact = TimeFact(
        key="date_trunc:day:o.created_at:UTC",
        timestamp_column="o.created_at",
        grain="day",
        timezone="UTC",
        boundary_predicates=(boundary_filter,),
        raw_sql="date_trunc('day', o.created_at AT TIME ZONE 'UTC')",
    )

    canonical_sql = (
        "select date_trunc('day', o.created_at AT TIME ZONE 'UTC') as metric_date, "
        "sum(o.net_amount) filter (where o.refunded_at is null) as revenue "
        "from analytics.orders o "
        "join analytics.users u on o.user_id = u.id and u.is_test_account = false "
        "where o.is_deleted = false "
        "and o.created_at >= timestamp '2024-01-01' "
        "group by 1 "
        "having sum(o.net_amount) > 0"
    )

    divergent_sql = canonical_sql.replace("where o.is_deleted = false and ", "where ")
    unknown_sql = "select * from unresolved_runtime_relation"

    lineage = LineageInfo(
        direct_upstreams=("analytics.orders", "analytics.users"),
        leaf_sources=("raw.stripe_charges", "raw.app_users"),
        datahub_upstreams=(
            "urn:li:dataset:(urn:li:dataPlatform:postgres,analytics.orders,DEV)",
            "urn:li:dataset:(urn:li:dataPlatform:postgres,analytics.users,DEV)",
        ),
    )

    def asset(name: str, sql: str, canonical: bool, materialized: str = "table") -> MetricAsset:
        return MetricAsset(
            asset_id=f"asset:{name}",
            name=name,
            datahub_urn=f"urn:li:dataset:(urn:li:dataPlatform:postgres,analytics.{name},DEV)",
            dbt_unique_id=f"model.metriccourt.{name}",
            sql_path=f"models/marts/{name}.sql",
            compiled_sql=sql,
            dialect="postgres",
            lineage=lineage,
            meta={
                "dbt_resource_type": "model",
                "materialized": materialized,
                "is_canonical": canonical,
                "metric_name": "revenue",
            },
        )

    canonical_asset = asset("mart_revenue_canonical", canonical_sql, True)
    conforming_asset = asset("mart_revenue_copy", canonical_sql, False)
    divergent_asset = asset("mart_revenue_p1_missing_soft_delete", divergent_sql, False)
    unknown_asset = asset("mart_revenue_unknown", unknown_sql, False, materialized="view")

    canonical_semantics = SqlSemantics(
        asset=canonical_asset,
        parse_ok=True,
        parse_error=None,
        normalized_sql=canonical_sql,
        source_tables=("analytics.orders", "analytics.users"),
        table_aliases={"o": "analytics.orders", "u": "analytics.users"},
        joins=(join,),
        filters=(where_filter, boundary_filter, join_filter, having_filter),
        aggregates=(aggregate,),
        time_dimensions=(time_fact,),
        group_by_keys=("date_trunc('day', o.created_at AT TIME ZONE 'UTC')",),
        select_aliases=("metric_date", "revenue"),
    )

    finding = DiffFinding(
        finding_id="finding-revenue-P1-001",
        pattern=Pattern.P1_FILTER,
        reason_code=ReasonCode.P1_FILTER_MISSING,
        severity="high",
        confidence="proven",
        canonical_asset_id=canonical_asset.asset_id,
        candidate_asset_id=divergent_asset.asset_id,
        canonical_fragment=where_filter.raw_sql,
        candidate_fragment=None,
        canonical_lines=(5, 5),
        candidate_lines=(5, 5),
        details={
            "missing_filter_key": where_filter.key,
            "concept": "soft_delete",
            "candidate_model": divergent_asset.name,
            "candidate_predicate_count": 2,
        },
        deterministic_summary="Candidate model is missing required soft-delete filter.",
        narration="The court finds the candidate omitted the canonical soft-delete guard.",
    )

    metric = MetricSpec(
        name="revenue",
        owner="finance-analytics",
        canonical_asset_name=canonical_asset.name,
        canonical_dbt_unique_id=canonical_asset.dbt_unique_id,
        grain="day",
        required_filter_concepts=("soft_delete", "test_account", "refund"),
        source_assets=("analytics.orders", "analytics.users"),
    )

    metric_verdict = MetricVerdict(
        metric=metric,
        canonical_asset=canonical_asset,
        canonical_semantics=canonical_semantics,
        asset_verdicts=(
            AssetVerdict(
                asset=conforming_asset,
                status=VerdictStatus.CONFORMING,
                findings=(),
                unknown_reason=None,
            ),
            AssetVerdict(
                asset=divergent_asset,
                status=VerdictStatus.DIVERGENT,
                findings=(finding,),
                unknown_reason=None,
            ),
            AssetVerdict(
                asset=unknown_asset,
                status=VerdictStatus.UNKNOWN,
                findings=(),
                unknown_reason="Compiled SQL references a relation that was unavailable.",
            ),
        ),
        canonical_definition_markdown=(
            "# revenue\n\nDaily sum of non-refunded net order amount, excluding "
            "soft-deleted records and test-account activity."
        ),
        canonical_sql=canonical_sql,
    )

    return RunResult(
        run_id="run-2026-07-17T15:30:00Z",
        metric_verdict=metric_verdict,
        execution_samples=(
            ExecutionSample(
                asset_id=canonical_asset.asset_id,
                columns=("metric_date", "revenue"),
                rows=(("2026-07-16", 1250.75), ("2026-07-17", 980.0)),
                delta_vs_canonical="0.00",
                error=None,
            ),
            ExecutionSample(
                asset_id=divergent_asset.asset_id,
                columns=("metric_date", "revenue"),
                rows=(("2026-07-16", 1300.75),),
                delta_vs_canonical="+50.00",
                error=None,
            ),
            ExecutionSample(
                asset_id=unknown_asset.asset_id,
                columns=(),
                rows=(),
                delta_vs_canonical=None,
                error="relation not found: unresolved_runtime_relation",
            ),
        ),
        datahub_writeback=DataHubWritebackResult(
            attempted=True,
            glossary_term_urn="urn:li:glossaryTerm:metriccourt.revenue",
            canonical_tag_urn="urn:li:tag:metriccourt_canonical",
            nonconforming_tag_urn="urn:li:tag:metriccourt_nonconforming",
            updated_asset_urns=(
                canonical_asset.datahub_urn,
                divergent_asset.datahub_urn,
            ),
            errors=("timeout updating one aspect (retried ok)",),
        ),
        analytics_agent=AgentResult(
            attempted=True,
            skipped_reason=None,
            question="Which revenue model should I trust?",
            command=("datahub-agent", "ask", "--metric", "revenue"),
            stdout="Use mart_revenue_canonical; mart_revenue_p1_missing_soft_delete diverges.",
            stderr="",
            expected_mentions_hit=("mart_revenue_canonical",),
        ),
        llm_used=True,
        generated_at=datetime(2026, 7, 17, 15, 30, 0, tzinfo=timezone.utc),
    )


def test_run_result_json_round_trip():
    original = _build_fully_populated_run_result()
    dumped = original.model_dump_json()
    restored = RunResult.model_validate_json(dumped)
    assert restored == original
    # And the round trip is stable (canonical JSON in == JSON out).
    assert restored.model_dump_json() == dumped


def test_every_enum_serializes_to_its_string_value():
    for enum_cls in (Pattern, ReasonCode, VerdictStatus):
        adapter = TypeAdapter(enum_cls)
        for member in enum_cls:
            assert adapter.dump_python(member, mode="json") == member.value
            assert adapter.dump_json(member).decode() == f'"{member.value}"'


def test_enum_values_appear_as_plain_strings_in_dump():
    run = _build_fully_populated_run_result()
    dumped = run.model_dump(mode="json")
    verdicts = dumped["metric_verdict"]["asset_verdicts"]
    assert verdicts[0]["status"] == "conforming"
    assert verdicts[1]["status"] == "divergent"
    assert verdicts[2]["status"] == "unknown"
    finding = verdicts[1]["findings"][0]
    assert finding["pattern"] == "P1_filter_difference"
    assert finding["reason_code"] == "P1_FILTER_MISSING"


def test_models_are_frozen():
    run = _build_fully_populated_run_result()
    with pytest.raises(ValidationError):
        run.run_id = "mutated"
    with pytest.raises(ValidationError):
        run.metric_verdict.metric.name = "mutated"
    with pytest.raises(ValidationError):
        run.metric_verdict.asset_verdicts[1].findings[0].severity = "low"
    with pytest.raises(ValidationError):
        run.execution_samples[0].columns = ()
