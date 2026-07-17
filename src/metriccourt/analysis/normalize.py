"""SQL normalization pipeline — the foundation the diff engine stands on.

Targets sqlglot 27.x (developed and tested against sqlglot==27.27.0).

Pure module: imports only ``metriccourt.domain`` + ``sqlglot`` + stdlib.

``normalize(sql, dialect, schema)`` returns either a :class:`NormalizedTree`
whose ``normalized_sql`` is byte-identical for semantically equivalent ways of
writing the same query (alias games, BETWEEN vs >=/<=, IN-list order, NOT vs
``= false``, CTE vs inlined subquery, ``SELECT *`` vs explicit columns,
commuted AND, quoting/case games, comparison orientation, redundant parens,
constant-foldable arithmetic) — or a :class:`BailOut` with a human-readable
reason when the query uses constructs the deterministic diff engine refuses to
reason about (recursive CTEs, window functions, LATERAL, set operations,
deeply-chained CTEs, unparseable SQL).

ORDER BY / LIMIT are recorded on ``NormalizedTree.expression.meta`` under the
keys ``"order_by"`` and ``"limit"`` and stripped from the
equivalence-relevant form.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, SqlglotError
from sqlglot.optimizer.normalize import normalize as _cnf_normalize
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.qualify import qualify as _qualify
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.optimizer.simplify import simplify as _simplify

# noqa: F401 — imported to assert the dependency contract of this pure module.
import metriccourt.domain  # noqa: F401

_MAX_CTE_DEPTH = 5


@dataclass(frozen=True)
class BailOut:
    """Normalization refused; ``reason`` is human-readable."""

    reason: str


@dataclass(frozen=True)
class NormalizedTree:
    """A fully normalized SQL tree plus attribution metadata."""

    expression: exp.Expression
    alias_map: dict[str, str] = field(default_factory=dict)
    normalized_sql: str = ""


class _Bail(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def normalize(sql: str, dialect: str, schema: dict | None) -> NormalizedTree | BailOut:
    """Normalize *sql* to a canonical, deterministic form.

    Pipeline: parse -> bail-out detection -> CTE inlining -> qualify (star
    expansion, column qualification, identifier case) -> canonical aliasing ->
    predicate canonicalization -> ORDER BY / LIMIT stripping.
    """
    try:
        try:
            expression = sqlglot.parse_one(sql, read=dialect)
        except ParseError as err:
            raise _Bail(f"unparseable SQL: {err}") from err
        if expression is None:
            raise _Bail("unparseable SQL: empty parse result")

        _detect_bailouts(expression)
        expression = _inline_ctes(expression)
        _detect_bailouts(expression)  # constructs surfaced by inlined CTE bodies

        try:
            expression = _qualify(
                expression,
                dialect=dialect,
                schema=schema,
                quote_identifiers=False,
            )
        except SqlglotError as err:
            raise _Bail(f"qualify failed: {err}") from err
        expression = normalize_identifiers(expression, dialect=dialect)
        _unquote_safe_identifiers(expression)

        alias_map = _canonicalize_aliases(expression, dialect)
        expression = _canonicalize_predicates(expression, dialect)
        _strip_order_and_limit(expression, dialect)

        normalized_sql = expression.sql(dialect=dialect, pretty=True)
        return NormalizedTree(
            expression=expression,
            alias_map=alias_map,
            normalized_sql=normalized_sql,
        )
    except _Bail as bail:
        return BailOut(reason=bail.reason)


# ---------------------------------------------------------------------------
# bail-out detection


def _detect_bailouts(expression: exp.Expression) -> None:
    if isinstance(expression, (exp.Union, exp.Except, exp.Intersect)):
        kind = type(expression).__name__.upper()
        raise _Bail(f"set operation at top level: {kind}")
    if expression.find(exp.Window) is not None:
        raise _Bail("window function")
    if expression.find(exp.Lateral) is not None:
        raise _Bail("LATERAL construct")
    for with_node in expression.find_all(exp.With):
        if with_node.args.get("recursive"):
            raise _Bail("recursive CTE")


# ---------------------------------------------------------------------------
# identifier canonicalization

_SAFE_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*\Z")


def _unquote_safe_identifiers(expression: exp.Expression) -> None:
    """Drop quoting from identifiers that are safe unquoted.

    ``normalize_identifiers`` lowercases unquoted identifiers but preserves
    the ``quoted`` flag on quoted ones, so ``"orders"`` and ``orders`` would
    otherwise render differently.  Identifiers that are already
    lowercase-safe are unquoted so both spellings become byte-identical.
    """
    for identifier in expression.find_all(exp.Identifier):
        if identifier.quoted and _SAFE_IDENTIFIER.fullmatch(identifier.name):
            identifier.set("quoted", False)


# ---------------------------------------------------------------------------
# CTE inlining


def _inline_ctes(expression: exp.Expression) -> exp.Expression:
    """Inline every CTE as a derived table via recursive substitution.

    Bails out on recursive CTEs (explicit or self-referencing) and when the
    substitution chain exceeds ``_MAX_CTE_DEPTH`` rounds.
    """
    depth = 0
    while True:
        with_node = expression.find(exp.With)
        if with_node is None:
            return expression
        if with_node.args.get("recursive"):
            raise _Bail("recursive CTE")

        ctes: dict[str, exp.Expression] = {}
        for cte in with_node.expressions:
            name = cte.alias_or_name.lower()
            body = cte.this
            for table in body.find_all(exp.Table):
                if table.name.lower() == name:
                    raise _Bail("recursive CTE")
            ctes[name] = body
        with_node.pop()

        while True:
            targets = [
                t
                for t in expression.find_all(exp.Table)
                if t.name.lower() in ctes
            ]
            if not targets:
                break
            depth += 1
            if depth > _MAX_CTE_DEPTH:
                raise _Bail(
                    f"CTE inlining depth exceeds {_MAX_CTE_DEPTH}"
                )
            for table in targets:
                body = ctes[table.name.lower()].copy()
                alias = table.alias or table.name
                subquery = exp.Subquery(
                    this=body,
                    alias=exp.TableAlias(this=exp.to_identifier(alias)),
                )
                table.replace(subquery)


# ---------------------------------------------------------------------------
# canonical aliasing


def _canonicalize_aliases(expression: exp.Expression, dialect: str) -> dict[str, str]:
    """Rewrite relation aliases to deterministic canonical names.

    Tables get an alias derived from their fully-qualified source name;
    derived tables get positional ``_q_{n}`` aliases (traversal order).
    Returns the original-alias -> fully-qualified-name map for fragment
    attribution.
    """
    alias_map: dict[str, str] = {}
    q_counter = 0
    for scope in traverse_scope(expression):
        renames: dict[str, str] = {}
        used: set[str] = set()
        for name, source in scope.sources.items():
            if isinstance(source, exp.Table):
                parts = [
                    source.args.get("catalog"),
                    source.args.get("db"),
                    source.this,
                ]
                fq = ".".join(p.name for p in parts if p)
                base = re.sub(r"[^0-9A-Za-z_]", "_", fq)
            else:  # derived table (inlined CTE / subquery) -> positional
                fq = ""
                base = f"_q_{q_counter}"
                q_counter += 1
            new = base
            suffix = 2
            while new in used:
                new = f"{base}_{suffix}"
                suffix += 1
            used.add(new)
            renames[name] = new
            alias_map.setdefault(name, fq or new)

            if isinstance(source, exp.Table):
                source.set(
                    "alias", exp.TableAlias(this=exp.to_identifier(new))
                )
            else:
                subquery = source.expression.parent
                if isinstance(subquery, exp.Subquery):
                    subquery.set(
                        "alias", exp.TableAlias(this=exp.to_identifier(new))
                    )
        for column in scope.columns:
            if column.table and column.table in renames:
                column.set("table", exp.to_identifier(renames[column.table]))
    return alias_map


# ---------------------------------------------------------------------------
# predicate canonicalization


_SWAP: dict[type, type] = {
    exp.EQ: exp.EQ,
    exp.NEQ: exp.NEQ,
    exp.LT: exp.GT,
    exp.GT: exp.LT,
    exp.LTE: exp.GTE,
    exp.GTE: exp.LTE,
}

_LITERALISH = (exp.Literal, exp.Boolean, exp.Null)


def _canonicalize_predicates(
    expression: exp.Expression, dialect: str
) -> exp.Expression:
    expression = _unwrap_parens(expression)
    expression = _expand_between(expression)
    try:
        expression = _cnf_normalize(expression)
        expression = _simplify(expression, dialect=dialect)
    except SqlglotError as err:
        raise _Bail(f"predicate normalization failed: {err}") from err
    expression = _rewrite_not_boolcol(expression)
    expression = _orient_comparisons(expression)
    _sort_in_lists(expression, dialect)
    _sort_conjuncts(expression, dialect)
    return expression


def _unwrap_parens(expression: exp.Expression) -> exp.Expression:
    while True:
        paren = expression.find(exp.Paren)
        if paren is None:
            return expression
        paren.replace(paren.this)


def _expand_between(expression: exp.Expression) -> exp.Expression:
    for between in list(expression.find_all(exp.Between)):
        operand = between.this
        low = between.args["low"]
        high = between.args["high"]
        replacement = exp.and_(
            exp.GTE(this=operand.copy(), expression=low),
            exp.LTE(this=operand.copy(), expression=high),
            copy=False,
        )
        between.replace(replacement)
    return expression


def _rewrite_not_boolcol(expression: exp.Expression) -> exp.Expression:
    for not_node in list(expression.find_all(exp.Not)):
        inner = not_node.this
        if isinstance(inner, exp.Column):
            not_node.replace(
                exp.EQ(this=inner.copy(), expression=exp.false())
            )
    return expression


def _orient_comparisons(expression: exp.Expression) -> exp.Expression:
    for cls, flipped in _SWAP.items():
        for node in list(expression.find_all(cls)):
            if type(node) is not cls:
                continue
            left = node.this
            right = node.expression
            if isinstance(left, _LITERALISH) and not isinstance(
                right, _LITERALISH
            ):
                node.replace(
                    flipped(this=right.copy(), expression=left.copy())
                )
    return expression


def _sort_in_lists(expression: exp.Expression, dialect: str) -> None:
    for in_node in expression.find_all(exp.In):
        members = in_node.args.get("expressions")
        if members:
            in_node.set(
                "expressions",
                sorted(members, key=lambda e: e.sql(dialect=dialect)),
            )


def _sort_conjuncts(expression: exp.Expression, dialect: str) -> None:
    """Flatten AND trees and sort conjuncts lexicographically by text."""
    roots = [
        node
        for node in expression.find_all(exp.And)
        if not isinstance(node.parent, exp.And)
    ]
    for root in roots:
        conjuncts = list(root.flatten())
        conjuncts.sort(key=lambda e: e.sql(dialect=dialect))
        rebuilt = conjuncts[0].copy()
        for conjunct in conjuncts[1:]:
            rebuilt = exp.And(this=rebuilt, expression=conjunct.copy())
        root.replace(rebuilt)


# ---------------------------------------------------------------------------
# ORDER BY / LIMIT


def _strip_order_and_limit(expression: exp.Expression, dialect: str) -> None:
    order = expression.args.pop("order", None)
    if order is not None:
        expression.meta["order_by"] = order.sql(dialect=dialect)
    limit = expression.args.pop("limit", None)
    if limit is not None:
        expression.meta["limit"] = limit.sql(dialect=dialect)
