"""Hand-built ``SqlSemantics`` builders for the WP-09 diff-rule unit tests."""

from __future__ import annotations

from metriccourt.analysis.semantics import TableProfile
from metriccourt.diff.engine import DiffContext
from metriccourt.domain import (
    AggregateFact,
    JoinFact,
    LineageInfo,
    MetricAsset,
    MetricSpec,
    PredicateFact,
    SqlSemantics,
    TimeFact,
)


def asset(
    asset_id: str = "model.demo.candidate",
    *,
    compiled_sql: str = "select 1",
    leaf_sources: tuple[str, ...] = (),
    datahub_upstreams: tuple[str, ...] = (),
    direct_upstreams: tuple[str, ...] = (),
) -> MetricAsset:
    return MetricAsset(
        asset_id=asset_id,
        name=asset_id.rsplit(".", 1)[-1],
        datahub_urn=None,
        dbt_unique_id=asset_id,
        sql_path=None,
        compiled_sql=compiled_sql,
        dialect="postgres",
        lineage=LineageInfo(
            direct_upstreams=direct_upstreams,
            leaf_sources=leaf_sources,
            datahub_upstreams=datahub_upstreams,
        ),
    )


def pred(
    key: str,
    *,
    concept: str | None = None,
    clause: str = "where",
    raw_sql: str | None = None,
) -> PredicateFact:
    return PredicateFact(
        key=key,
        concept=concept,
        clause=clause,  # type: ignore[arg-type]
        raw_sql=raw_sql if raw_sql is not None else key,
    )


def agg(
    function: str = "sum",
    *,
    distinct: bool = False,
    expr: str = "net_amount",
    alias: str | None = None,
    filter_predicates: tuple[PredicateFact, ...] = (),
) -> AggregateFact:
    return AggregateFact(
        key=f"{function}:distinct={str(distinct).lower()}:expr={expr}",
        function=function,
        distinct=distinct,
        expression_key=expr,
        expression_raw_sql=expr,
        output_alias=alias,
        filter_predicates=filter_predicates,
    )


def join(
    right_ref: str,
    *,
    left_ref: str | None = None,
    join_type: str = "inner",
    condition_keys: tuple[str, ...] = (),
    cardinality: str = "fanout_risk",
) -> JoinFact:
    return JoinFact(
        key=(
            f"{join_type}:{left_ref or '?'}->{right_ref}:"
            f"on={','.join(condition_keys) or 'none'}"
        ),
        join_type=join_type,
        left_ref=left_ref,
        right_ref=right_ref,
        condition_keys=condition_keys,
        cardinality=cardinality,  # type: ignore[arg-type]
        raw_sql=f"{join_type.upper()} JOIN {right_ref} ON {' AND '.join(condition_keys)}",
    )


def timefact(
    column: str,
    *,
    grain: str | None = None,
    timezone: str | None = None,
    boundary_predicates: tuple[PredicateFact, ...] = (),
) -> TimeFact:
    return TimeFact(
        key=f"{column}:{grain or 'none'}:{timezone or 'none'}",
        timestamp_column=column,
        grain=grain,
        timezone=timezone,
        boundary_predicates=boundary_predicates,
        raw_sql=f"DATE_TRUNC('{grain or 'day'}', {column})",
    )


def semantics(
    asset_id: str = "model.demo.candidate",
    *,
    compiled_sql: str = "select 1",
    parse_ok: bool = True,
    parse_error: str | None = None,
    source_tables: tuple[str, ...] = (),
    table_aliases: dict[str, str] | None = None,
    joins: tuple[JoinFact, ...] = (),
    filters: tuple[PredicateFact, ...] = (),
    aggregates: tuple[AggregateFact, ...] = (),
    time_dimensions: tuple[TimeFact, ...] = (),
    group_by_keys: tuple[str, ...] = (),
    select_aliases: tuple[str, ...] = (),
    leaf_sources: tuple[str, ...] = (),
    datahub_upstreams: tuple[str, ...] = (),
) -> SqlSemantics:
    return SqlSemantics(
        asset=asset(
            asset_id,
            compiled_sql=compiled_sql,
            leaf_sources=leaf_sources,
            datahub_upstreams=datahub_upstreams,
        ),
        parse_ok=parse_ok,
        parse_error=parse_error,
        normalized_sql=compiled_sql,
        source_tables=source_tables,
        table_aliases=table_aliases or {},
        joins=joins,
        filters=filters,
        aggregates=aggregates,
        time_dimensions=time_dimensions,
        group_by_keys=group_by_keys,
        select_aliases=select_aliases,
    )


def context(
    metric_name: str = "revenue",
    *,
    required_filter_concepts: tuple[str, ...] = (),
    table_profiles: dict[str, TableProfile] | None = None,
) -> DiffContext:
    return DiffContext(
        metric=MetricSpec(
            name=metric_name,
            required_filter_concepts=required_filter_concepts,
        ),
        table_profiles=table_profiles or {},
        required_filter_concepts=required_filter_concepts,
    )
