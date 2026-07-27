"""Turn normalized SQL into the semantic fingerprint (:class:`SqlSemantics`).

Pure module: ``metriccourt.domain`` + ``metriccourt.analysis`` + ``sqlglot``.

``extract_semantics(asset, table_profiles)`` runs the WP-07 normalization
pipeline and performs one tree walk over the normalized expression to fill
source tables, filters, joins (with proven cardinality where dbt unique tests
allow it), aggregates, time dimensions, group-by keys and select aliases.
A :class:`~metriccourt.analysis.normalize.BailOut` becomes a fingerprint with
``parse_ok=False`` and empty fact tuples — never an exception.
"""

from __future__ import annotations

import re

from sqlglot import exp

from metriccourt.analysis.normalize import BailOut, normalize
from metriccourt.analysis.semantics import classify_filter_concept
from metriccourt.domain import (
    AggregateFact,
    JoinFact,
    MetricAsset,
    PredicateFact,
    SqlSemantics,
    TableProfile,
    TimeFact,
)

_WS_RE = re.compile(r"\s+")
_QUOTE_RE = re.compile(r'["`\[\]]')

_TRUNC_TYPES = (exp.DateTrunc, exp.TimestampTrunc)
_RANGE_TYPES = (exp.GT, exp.GTE, exp.LT, exp.LTE)

_FANOUT_NAME_MARKERS = (
    "_items",
    "_item",
    "_lines",
    "_line",
    "_details",
    "_detail",
    "events",
    "pageviews",
    "page_views",
    "clicks",
    "impressions",
    "logs",
    "transactions",
    "sessions",
)


def extract_semantics(
    asset: MetricAsset,
    table_profiles: dict[str, TableProfile] | None,
) -> SqlSemantics:
    """Extract the semantic fingerprint of *asset*'s compiled SQL."""
    profiles = _canonical_profiles(table_profiles or {})

    if not asset.compiled_sql.strip():
        return _failed(asset, "asset has no compiled SQL")

    result = normalize(asset.compiled_sql, asset.dialect, None)
    if isinstance(result, BailOut):
        return _failed(asset, result.reason)

    tree = result.expression
    dialect = asset.dialect

    parsed_tables, table_aliases = _collect_tables(tree, dialect)
    for original_alias, target in sorted(result.alias_map.items()):
        table_aliases.setdefault(original_alias, _canon_relation(target))

    source_tables = _cross_check_lineage(parsed_tables, asset)

    filters = _collect_filters(tree, dialect)
    joins = _collect_joins(tree, table_aliases, profiles, dialect)
    aggregates = _collect_aggregates(tree, dialect)
    time_dimensions = _collect_time_dimensions(tree, dialect)
    group_by_keys, select_aliases = _collect_group_and_aliases(tree, dialect)

    return SqlSemantics(
        asset=asset,
        parse_ok=True,
        parse_error=None,
        normalized_sql=result.normalized_sql,
        source_tables=source_tables,
        table_aliases=dict(sorted(table_aliases.items())),
        joins=joins,
        filters=filters,
        aggregates=aggregates,
        time_dimensions=time_dimensions,
        group_by_keys=group_by_keys,
        select_aliases=select_aliases,
    )


def _failed(asset: MetricAsset, reason: str) -> SqlSemantics:
    return SqlSemantics(
        asset=asset,
        parse_ok=False,
        parse_error=reason,
        normalized_sql="",
        source_tables=(),
        table_aliases={},
        joins=(),
        filters=(),
        aggregates=(),
        time_dimensions=(),
        group_by_keys=(),
        select_aliases=(),
    )


# ---------------------------------------------------------------------------
# small canonicalization helpers


def _canon_relation(relation: str) -> str:
    return _QUOTE_RE.sub("", relation).replace(" ", "").lower()


def _base_name(relation: str) -> str:
    key = _canon_relation(relation)
    return key.rsplit(".", 1)[-1] if key else ""


def _sql(node: exp.Expression, dialect: str) -> str:
    return _WS_RE.sub(" ", node.sql(dialect=dialect)).strip()


def _key_sql(node: exp.Expression, dialect: str) -> str:
    return _QUOTE_RE.sub("", _sql(node, dialect)).lower()


def _split_conjuncts(condition: exp.Expression) -> tuple[exp.Expression, ...]:
    if isinstance(condition, exp.And):
        return _split_conjuncts(condition.this) + _split_conjuncts(condition.expression)
    if isinstance(condition, exp.Paren):
        return _split_conjuncts(condition.this)
    return (condition,)


def _clause_condition(clause: exp.Expression | None) -> exp.Expression | None:
    if clause is None:
        return None
    if isinstance(clause, (exp.Where, exp.Having, exp.Qualify)):
        return clause.this
    return clause


def _is_column_equality(node: exp.Expression) -> bool:
    return (
        isinstance(node, exp.EQ)
        and isinstance(node.this, exp.Column)
        and isinstance(node.expression, exp.Column)
    )


# ---------------------------------------------------------------------------
# source tables & aliases


def _collect_tables(
    tree: exp.Expression, dialect: str
) -> tuple[tuple[str, ...], dict[str, str]]:
    tables: list[str] = []
    seen: set[str] = set()
    aliases: dict[str, str] = {}

    for table in tree.find_all(exp.Table):
        parts = [table.args.get("catalog"), table.args.get("db"), table.this]
        relation = _canon_relation(
            ".".join(part.name for part in parts if isinstance(part, exp.Identifier))
            or table.name
        )
        if not relation:
            continue
        if relation not in seen:
            seen.add(relation)
            tables.append(relation)
        alias = table.alias_or_name
        if alias:
            aliases[_canon_relation(alias)] = relation

    return tuple(tables), aliases


def _cross_check_lineage(
    parsed_tables: tuple[str, ...], asset: MetricAsset
) -> tuple[str, ...]:
    """Cross-check parsed tables against manifest lineage; manifest wins."""
    upstream_bases = [
        uid.rsplit(".", 1)[-1].lower() for uid in asset.lineage.direct_upstreams
    ]
    if not upstream_bases:
        return parsed_tables

    parsed_by_base = {_base_name(rel): rel for rel in parsed_tables}
    if set(parsed_by_base) == set(upstream_bases):
        return parsed_tables

    # Conflict: manifest wins. Keep parsed relation spellings where the base
    # names agree; represent manifest-only upstreams by their base name.
    out: list[str] = []
    for base in dict.fromkeys(upstream_bases):
        out.append(parsed_by_base.get(base, base))
    return tuple(out)


# ---------------------------------------------------------------------------
# filters


def _predicate_fact(
    node: exp.Expression, clause: str, dialect: str
) -> PredicateFact:
    key = _key_sql(node, dialect)
    return PredicateFact(
        key=key,
        concept=classify_filter_concept(key),
        clause=clause,  # type: ignore[arg-type]
        raw_sql=_sql(node, dialect),
    )


def _collect_filters(tree: exp.Expression, dialect: str) -> tuple[PredicateFact, ...]:
    facts: dict[tuple[str, str], PredicateFact] = {}

    for select in tree.find_all(exp.Select):
        for clause_name, arg_name in (("where", "where"), ("having", "having")):
            condition = _clause_condition(select.args.get(arg_name))
            if condition is None:
                continue
            for conjunct in _split_conjuncts(condition):
                fact = _predicate_fact(conjunct, clause_name, dialect)
                facts.setdefault((fact.clause, fact.key), fact)

    for join in tree.find_all(exp.Join):
        condition = join.args.get("on")
        if condition is None:
            continue
        for conjunct in _split_conjuncts(condition):
            if _is_column_equality(conjunct):
                continue  # pure join keys live on the JoinFact
            fact = _predicate_fact(conjunct, "join_on", dialect)
            facts.setdefault((fact.clause, fact.key), fact)

    return tuple(facts.values())


# ---------------------------------------------------------------------------
# joins


def _collect_joins(
    tree: exp.Expression,
    table_aliases: dict[str, str],
    profiles: dict[str, TableProfile],
    dialect: str,
) -> tuple[JoinFact, ...]:
    facts: list[JoinFact] = []

    for join in tree.find_all(exp.Join):
        right = join.this
        if isinstance(right, exp.Table):
            right_alias = _canon_relation(right.alias_or_name)
            right_ref = table_aliases.get(right_alias) or _canon_relation(right.name)
        else:
            right_alias = _canon_relation(right.alias_or_name or "")
            right_ref = table_aliases.get(right_alias, right_alias) or None

        condition_keys: list[str] = []
        right_join_columns: set[str] = set()
        left_ref: str | None = None

        condition = join.args.get("on")
        if condition is not None:
            for conjunct in _split_conjuncts(condition):
                condition_keys.append(_key_sql(conjunct, dialect))
                if not _is_column_equality(conjunct):
                    continue
                for column, other in (
                    (conjunct.this, conjunct.expression),
                    (conjunct.expression, conjunct.this),
                ):
                    if _canon_relation(column.table or "") == right_alias:
                        right_join_columns.add(column.name.lower())
                        other_alias = _canon_relation(other.table or "")
                        if left_ref is None and other_alias and other_alias != right_alias:
                            left_ref = table_aliases.get(other_alias, other_alias)
                        break

        for using_column in join.args.get("using") or ():
            name = str(getattr(using_column, "name", using_column)).lower()
            condition_keys.append(f"using:{name}")
            right_join_columns.add(name)

        join_type = _join_type(join)
        cardinality = _join_cardinality(right_ref, right_join_columns, profiles)

        facts.append(
            JoinFact(
                key=(
                    f"{join_type}:{left_ref or '?'}->{right_ref or '?'}:"
                    f"on={','.join(condition_keys) or 'none'}"
                ),
                join_type=join_type,
                left_ref=left_ref,
                right_ref=right_ref,
                condition_keys=tuple(condition_keys),
                cardinality=cardinality,  # type: ignore[arg-type]
                raw_sql=_sql(join, dialect),
            )
        )

    return tuple(facts)


def _join_type(join: exp.Join) -> str:
    side = str(join.args.get("side") or "").strip().lower()
    kind = str(join.args.get("kind") or "").strip().lower()
    if side and kind:
        return f"{side}_{kind}"
    return side or kind or "inner"


def _join_cardinality(
    right_ref: str | None,
    right_join_columns: set[str],
    profiles: dict[str, TableProfile],
) -> str:
    profile = _profile_for(right_ref, profiles)
    if profile is not None and right_join_columns:
        for unique_key in profile.unique_keys:
            columns = {column.lower() for column in unique_key}
            if columns and columns <= right_join_columns:
                return "many_to_one"

    if right_ref and any(
        marker in _base_name(right_ref) for marker in _FANOUT_NAME_MARKERS
    ):
        return "fanout_risk"

    return "unknown"


def _canonical_profiles(
    table_profiles: dict[str, TableProfile],
) -> dict[str, TableProfile]:
    out: dict[str, TableProfile] = {}
    for key, profile in table_profiles.items():
        out[_canon_relation(key)] = profile
        out.setdefault(_canon_relation(profile.relation), profile)
    return out


def _profile_for(
    right_ref: str | None, profiles: dict[str, TableProfile]
) -> TableProfile | None:
    if not right_ref:
        return None
    key = _canon_relation(right_ref)
    if key in profiles:
        return profiles[key]
    base = _base_name(key)
    for candidate_key, profile in profiles.items():
        if _base_name(candidate_key) == base:
            return profile
    return None


# ---------------------------------------------------------------------------
# aggregates


def _collect_aggregates(
    tree: exp.Expression, dialect: str
) -> tuple[AggregateFact, ...]:
    facts: dict[tuple[str, str | None], AggregateFact] = {}

    for node in tree.find_all(exp.AggFunc):
        function = node.sql_name().lower()
        distinct, expression = _agg_expression(node)

        expression_key = (
            _key_sql(_unqualified(expression), dialect) if expression is not None else "*"
        )
        expression_raw_sql = _sql(expression, dialect) if expression is not None else "*"
        filter_predicates = _agg_filter_predicates(node, dialect)
        output_alias = _output_alias(node)

        fact = AggregateFact(
            key=f"{function}:distinct={str(distinct).lower()}:expr={expression_key}",
            function=function,
            distinct=distinct,
            expression_key=expression_key,
            expression_raw_sql=expression_raw_sql,
            output_alias=output_alias,
            filter_predicates=filter_predicates,
        )
        facts.setdefault((fact.key, fact.output_alias), fact)

    return tuple(facts.values())


def _agg_expression(node: exp.AggFunc) -> tuple[bool, exp.Expression | None]:
    distinct = bool(node.args.get("distinct"))
    expression = node.args.get("this")

    if isinstance(expression, exp.Distinct):
        distinct = True
        inner = expression.expressions or ([expression.this] if expression.this else [])
        if len(inner) == 1:
            expression = inner[0]
        elif inner:
            expression = exp.Tuple(expressions=[item.copy() for item in inner])
        else:
            expression = None

    if isinstance(expression, exp.Star):
        expression = None

    return distinct, expression


def _unqualified(expression: exp.Expression) -> exp.Expression:
    copied = expression.copy()
    for column in copied.find_all(exp.Column):
        column.set("table", None)
    if isinstance(copied, exp.Column):
        copied.set("table", None)
    return copied


def _agg_filter_predicates(
    node: exp.AggFunc, dialect: str
) -> tuple[PredicateFact, ...]:
    parent = node.parent
    condition: exp.Expression | None = None

    if isinstance(parent, exp.Filter):
        condition = _clause_condition(parent.expression)
    else:
        filter_arg = node.args.get("filter")
        if filter_arg is not None:
            condition = _clause_condition(filter_arg)

    if condition is None:
        return ()

    return tuple(
        _predicate_fact(conjunct, "aggregate_filter", dialect)
        for conjunct in _split_conjuncts(condition)
    )


def _output_alias(node: exp.Expression) -> str | None:
    current = node.parent
    while current is not None:
        if isinstance(current, exp.Select):
            return None
        if isinstance(current, exp.Alias) and isinstance(current.parent, exp.Select):
            return current.alias
        current = current.parent
    return None


# ---------------------------------------------------------------------------
# time dimensions


def _collect_time_dimensions(
    tree: exp.Expression, dialect: str
) -> tuple[TimeFact, ...]:
    entries: dict[tuple[str, str | None, str | None], str] = {}

    for node in tree.walk():
        parsed = _time_entry(node)
        if parsed is None:
            continue
        column, grain, timezone = parsed
        entries.setdefault((column, grain, timezone), _sql(node, dialect))

    boundary_by_column: dict[str, list[PredicateFact]] = {}
    boundary_tz: dict[str, str | None] = {}
    for select in tree.find_all(exp.Select):
        condition = _clause_condition(select.args.get("where"))
        if condition is None:
            continue
        for conjunct in _split_conjuncts(condition):
            parsed = _boundary_column(conjunct)
            if parsed is None:
                continue
            column, timezone = parsed
            fact = _predicate_fact(conjunct, "where", dialect)
            bucket = boundary_by_column.setdefault(column, [])
            if all(existing.key != fact.key for existing in bucket):
                bucket.append(fact)
            boundary_tz.setdefault(column, timezone)

    facts: list[TimeFact] = []
    covered: set[str] = set()

    for (column, grain, timezone), raw_sql in entries.items():
        covered.add(column)
        facts.append(
            TimeFact(
                key=f"{column}:{grain or 'none'}:{timezone or 'none'}",
                timestamp_column=column,
                grain=grain,
                timezone=timezone,
                boundary_predicates=tuple(boundary_by_column.get(column, ())),
                raw_sql=raw_sql,
            )
        )

    for column, predicates in boundary_by_column.items():
        if column in covered:
            continue
        timezone = boundary_tz.get(column)
        facts.append(
            TimeFact(
                key=f"{column}:range:{timezone or 'none'}",
                timestamp_column=column,
                grain=None,
                timezone=timezone,
                boundary_predicates=tuple(predicates),
                raw_sql=" AND ".join(fact.raw_sql for fact in predicates),
            )
        )

    return tuple(facts)


def _time_entry(node: exp.Expression) -> tuple[str, str | None, str | None] | None:
    """Return ``(timestamp_column, grain, timezone)`` for a time expression."""
    if isinstance(node, _TRUNC_TYPES):
        unit = node.args.get("unit")
        grain = _unit_value(unit)
        inner, timezone = _unwrap_timezone(node.this)
        column = _first_column_name(inner)
        if column is None:
            return None
        return column, grain, timezone

    if isinstance(node, exp.Extract):
        grain = _unit_value(node.this)
        inner, timezone = _unwrap_timezone(node.expression)
        column = _first_column_name(inner)
        if column is None:
            return None
        return column, grain, timezone

    if isinstance(node, exp.Cast) and node.to.is_type("date"):
        inner = node.this
        if any(isinstance(sub, _TRUNC_TYPES + (exp.Extract,)) for sub in inner.walk()):
            return None  # handled via the inner trunc/extract node
        inner, timezone = _unwrap_timezone(inner)
        column = _first_column_name(inner)
        if column is None or not _looks_timestamp(column):
            return None
        return column, "day", timezone

    return None


def _unit_value(unit: exp.Expression | None) -> str | None:
    if unit is None:
        return None
    if isinstance(unit, (exp.Var, exp.Identifier, exp.Column)):
        return str(unit.name).lower()
    if isinstance(unit, exp.Literal):
        return str(unit.this).lower()
    return str(unit).lower() or None


def _unwrap_timezone(
    expression: exp.Expression,
) -> tuple[exp.Expression, str | None]:
    current = expression
    timezone: str | None = None

    while True:
        if isinstance(current, (exp.Paren, exp.Cast)):
            current = current.this
            continue
        if isinstance(current, exp.AtTimeZone):
            zone = current.args.get("zone")
            if timezone is None and isinstance(zone, exp.Literal):
                timezone = str(zone.this)
            current = current.this
            continue
        if (
            isinstance(current, exp.Anonymous)
            and str(current.this).lower() == "timezone"
            and len(current.expressions) == 2
        ):
            zone, inner = current.expressions
            if timezone is None and isinstance(zone, exp.Literal):
                timezone = str(zone.this)
            current = inner
            continue
        return current, timezone


def _first_column_name(expression: exp.Expression) -> str | None:
    if isinstance(expression, exp.Column):
        return expression.name.lower()
    column = expression.find(exp.Column)
    return column.name.lower() if column is not None else None


def _looks_timestamp(column: str) -> bool:
    name = column.lower()
    return (
        name in {"date", "ds", "day"}
        or name.endswith("_at")
        or name.endswith("_date")
        or name.endswith("_time")
        or "timestamp" in name
        or "datetime" in name
    )


def _boundary_column(
    predicate: exp.Expression,
) -> tuple[str, str | None] | None:
    if not isinstance(predicate, _RANGE_TYPES):
        return None

    for side in (predicate.this, predicate.expression):
        if not isinstance(side, exp.Expression):
            continue
        inner, timezone = _unwrap_timezone(side)
        column = _first_column_name(inner)
        if column is not None and _looks_timestamp(column):
            return column, timezone

    return None


# ---------------------------------------------------------------------------
# group by / select aliases


def _collect_group_and_aliases(
    tree: exp.Expression, dialect: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    root = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if root is None:
        return (), ()

    select_aliases = tuple(
        expression.alias_or_name
        for expression in root.expressions
        if expression.alias_or_name
    )

    group = root.args.get("group")
    group_by_keys: tuple[str, ...] = ()
    if group is not None:
        seen: list[str] = []
        for expression in group.expressions:
            key = _key_sql(expression, dialect)
            if key not in seen:
                seen.append(key)
        group_by_keys = tuple(seen)

    return group_by_keys, select_aliases
