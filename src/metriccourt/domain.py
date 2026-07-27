"""Immutable domain types shared across MetricCourt layers.

This module is the single source of truth for all cross-layer types.
Every model is frozen (immutable after construction) and every enum is a
``StrEnum`` so values serialize to plain strings.

Draft-stable after merge: changes only via owner PR; hard freeze Jul 26.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

try:  # Python 3.11+
    from enum import StrEnum
except ImportError:  # pragma: no cover - Python < 3.11 fallback, same semantics
    from enum import Enum

    class StrEnum(str, Enum):
        """Backport of :class:`enum.StrEnum` for Python < 3.11."""

        __str__ = str.__str__

from pydantic import BaseModel, ConfigDict


class Pattern(StrEnum):
    """Deterministic metric divergence patterns MetricCourt can prove."""

    P1_FILTER = "P1_filter_difference"
    P2_JOIN_GRAIN = "P2_join_grain_difference"
    P3_TIME_WINDOW = "P3_time_window_difference"
    P4_AGGREGATION = "P4_aggregation_difference"
    P5_SOURCE_TABLE = "P5_source_table_difference"


class ReasonCode(StrEnum):
    """Machine-stable reason codes attached to deterministic findings."""

    P1_FILTER_MISSING = "P1_FILTER_MISSING"
    P1_FILTER_EXTRA = "P1_FILTER_EXTRA"
    P2_GRAIN_FANOUT = "P2_GRAIN_FANOUT"
    P3_TIME_COLUMN = "P3_TIME_COLUMN"
    P3_TIMEZONE = "P3_TIMEZONE"
    P3_BOUNDARY = "P3_BOUNDARY"
    P4_AGG_FUNC = "P4_AGG_FUNC"
    P4_AGG_ARG = "P4_AGG_ARG"
    P4_DISTINCTNESS = "P4_DISTINCTNESS"
    P5_SOURCE_DIVERGED = "P5_SOURCE_DIVERGED"


class VerdictStatus(StrEnum):
    """Final verdict for a candidate metric asset."""

    CONFORMING = "conforming"
    DIVERGENT = "divergent"
    UNKNOWN = "unknown"


class MetricSpec(BaseModel):
    """Canonical metric specification as declared by the metric owner."""

    model_config = ConfigDict(frozen=True)

    name: str
    owner: str | None = None
    canonical_asset_name: str | None = None
    canonical_dbt_unique_id: str | None = None
    grain: str | None = None
    required_filter_concepts: tuple[str, ...] = ()
    source_assets: tuple[str, ...] = ()


class LineageInfo(BaseModel):
    """Lineage identifiers collected from dbt and DataHub."""

    model_config = ConfigDict(frozen=True)

    direct_upstreams: tuple[str, ...] = ()
    leaf_sources: tuple[str, ...] = ()
    datahub_upstreams: tuple[str, ...] = ()


class MetricAsset(BaseModel):
    """A dbt/DataHub asset that may implement a metric."""

    model_config = ConfigDict(frozen=True)

    asset_id: str
    name: str
    datahub_urn: str | None
    dbt_unique_id: str | None
    sql_path: str | None
    compiled_sql: str
    dialect: str
    lineage: LineageInfo
    meta: dict[str, Any] = {}


class PredicateFact(BaseModel):
    """A normalized SQL predicate fact used by the diff engine."""

    model_config = ConfigDict(frozen=True)

    key: str  # canonical normalized SQL text — equality basis for P1
    concept: str | None  # test_account|soft_delete|refund|status|bot|active_status
    clause: Literal["where", "join_on", "having", "aggregate_filter"]
    raw_sql: str


class JoinFact(BaseModel):
    """A normalized SQL join fact."""

    model_config = ConfigDict(frozen=True)

    key: str
    join_type: str
    left_ref: str | None
    right_ref: str | None
    condition_keys: tuple[str, ...]
    cardinality: Literal["many_to_one", "fanout_risk", "unknown"]
    raw_sql: str


class AggregateFact(BaseModel):
    """A normalized SQL aggregate expression fact."""

    model_config = ConfigDict(frozen=True)

    key: str  # e.g. "sum:distinct=false:expr=net_amount"
    function: str
    distinct: bool
    expression_key: str
    expression_raw_sql: str
    output_alias: str | None
    filter_predicates: tuple[PredicateFact, ...] = ()


class TimeFact(BaseModel):
    """A normalized SQL time-dimension fact."""

    model_config = ConfigDict(frozen=True)

    key: str
    timestamp_column: str
    grain: str | None  # day|week|month
    timezone: str | None
    boundary_predicates: tuple[PredicateFact, ...] = ()
    raw_sql: str


class SqlSemantics(BaseModel):
    """Parsed semantic facts extracted from an asset's compiled SQL."""

    model_config = ConfigDict(frozen=True)

    asset: MetricAsset
    parse_ok: bool
    parse_error: str | None
    normalized_sql: str
    source_tables: tuple[str, ...]
    table_aliases: dict[str, str]
    joins: tuple[JoinFact, ...]
    filters: tuple[PredicateFact, ...]
    aggregates: tuple[AggregateFact, ...]
    time_dimensions: tuple[TimeFact, ...]
    group_by_keys: tuple[str, ...]
    select_aliases: tuple[str, ...]


class TableProfile(BaseModel):
    """Uniqueness facts about a relation.

    ``unique_keys`` holds column-name tuples, each proven unique (typically by
    a dbt ``unique`` test). ``source`` records where the proof came from.
    Produced by the analysis layer, consumed by the diff layer, so it lives in
    ``domain`` (the two are independent siblings and share only via this layer).
    """

    model_config = ConfigDict(frozen=True)

    relation: str
    unique_keys: tuple[tuple[str, ...], ...]
    source: Literal["dbt_tests", "schema_meta", "naming_heuristic"]


class DiffFinding(BaseModel):
    """A deterministic divergence finding between canonical and candidate SQL."""

    model_config = ConfigDict(frozen=True)

    finding_id: str
    pattern: Pattern
    reason_code: ReasonCode
    severity: Literal["high", "medium", "low"]
    confidence: Literal["proven", "heuristic"]
    canonical_asset_id: str
    candidate_asset_id: str
    canonical_fragment: str | None
    candidate_fragment: str | None
    canonical_lines: tuple[int, int] | None
    candidate_lines: tuple[int, int] | None
    details: dict[str, Any]
    deterministic_summary: str
    narration: str | None = None


class AssetVerdict(BaseModel):
    """Verdict for one candidate metric asset."""

    model_config = ConfigDict(frozen=True)

    asset: MetricAsset
    status: VerdictStatus
    findings: tuple[DiffFinding, ...]
    unknown_reason: str | None = None


class ExecutionSample(BaseModel):
    """Optional execution sample for a metric asset."""

    model_config = ConfigDict(frozen=True)

    asset_id: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    delta_vs_canonical: str | None = None
    error: str | None = None


class DataHubWritebackResult(BaseModel):
    """Outcome of writing MetricCourt verdicts back to DataHub."""

    model_config = ConfigDict(frozen=True)

    attempted: bool
    glossary_term_urn: str | None
    canonical_tag_urn: str | None
    nonconforming_tag_urn: str | None
    updated_asset_urns: tuple[str, ...]
    errors: tuple[str, ...] = ()


class AgentResult(BaseModel):
    """Outcome of an optional analytics-agent invocation."""

    model_config = ConfigDict(frozen=True)

    attempted: bool
    skipped_reason: str | None
    question: str | None
    command: tuple[str, ...]
    stdout: str
    stderr: str
    expected_mentions_hit: tuple[str, ...] = ()


class MetricVerdict(BaseModel):
    """Complete verdict package for one metric."""

    model_config = ConfigDict(frozen=True)

    metric: MetricSpec
    canonical_asset: MetricAsset
    canonical_semantics: SqlSemantics
    asset_verdicts: tuple[AssetVerdict, ...]
    canonical_definition_markdown: str
    canonical_sql: str


class RunResult(BaseModel):
    """Top-level immutable result for a MetricCourt run."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    metric_verdict: MetricVerdict
    execution_samples: tuple[ExecutionSample, ...] = ()
    datahub_writeback: DataHubWritebackResult | None = None
    analytics_agent: AgentResult | None = None
    llm_used: bool = False
    generated_at: datetime
