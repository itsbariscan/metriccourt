"""WP-07 acceptance tests: SQL normalization pipeline + fragment matching."""

from __future__ import annotations

from pathlib import Path

import pytest

from metriccourt.analysis.fragments import match_fragment_lines
from metriccourt.analysis.normalize import BailOut, NormalizedTree, normalize

FIXTURES = Path(__file__).parent.parent / "fixtures" / "sql"

DIALECT = "postgres"

SCHEMA = {
    "orders": {
        "id": "int",
        "customer_id": "int",
        "amount": "double",
        "is_test": "boolean",
        "status": "varchar",
        "created_at": "timestamp",
    },
    "customers": {
        "id": "int",
        "name": "varchar",
        "active": "boolean",
    },
}

PAIR_NAMES = sorted(
    p.name.removesuffix("_a.sql") for p in FIXTURES.glob("pair_*_a.sql")
)
BAIL_NAMES = sorted(p.name.removesuffix(".sql") for p in FIXTURES.glob("bail_*.sql"))


def _read(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_fixture_inventory() -> None:
    assert len(PAIR_NAMES) == 12
    assert len(BAIL_NAMES) == 6


@pytest.mark.parametrize("name", PAIR_NAMES)
def test_equivalence_pair_normalizes_byte_identical(name: str) -> None:
    result_a = normalize(_read(f"{name}_a.sql"), DIALECT, SCHEMA)
    result_b = normalize(_read(f"{name}_b.sql"), DIALECT, SCHEMA)
    assert isinstance(result_a, NormalizedTree), getattr(result_a, "reason", None)
    assert isinstance(result_b, NormalizedTree), getattr(result_b, "reason", None)
    assert result_a.normalized_sql == result_b.normalized_sql
    assert result_a.normalized_sql  # non-empty


@pytest.mark.parametrize("name", BAIL_NAMES)
def test_bailout_returns_reason(name: str) -> None:
    result = normalize(_read(f"{name}.sql"), DIALECT, SCHEMA)
    assert isinstance(result, BailOut)
    assert result.reason.strip()


def test_bailout_reasons_are_specific() -> None:
    assert "recursive" in normalize(
        _read("bail_01_recursive_cte.sql"), DIALECT, SCHEMA
    ).reason.lower()
    assert "window" in normalize(
        _read("bail_02_window_function.sql"), DIALECT, SCHEMA
    ).reason.lower()
    assert "lateral" in normalize(
        _read("bail_03_lateral.sql"), DIALECT, SCHEMA
    ).reason.lower()
    assert "depth" in normalize(
        _read("bail_05_cte_chain_depth.sql"), DIALECT, SCHEMA
    ).reason.lower()


def test_alias_map_records_original_aliases() -> None:
    result = normalize(_read("pair_01_alias_games_a.sql"), DIALECT, SCHEMA)
    assert isinstance(result, NormalizedTree)
    assert result.alias_map.get("o") == "orders"


def test_order_by_and_limit_are_stripped_and_recorded() -> None:
    with_order = normalize(
        "select id from orders order by created_at desc limit 10",
        DIALECT,
        SCHEMA,
    )
    without = normalize("select id from orders", DIALECT, SCHEMA)
    assert isinstance(with_order, NormalizedTree)
    assert isinstance(without, NormalizedTree)
    assert with_order.normalized_sql == without.normalized_sql
    assert "order_by" in with_order.expression.meta
    assert "limit" in with_order.expression.meta


def test_match_fragment_lines_happy_path() -> None:
    original = (
        "select\n"
        "  o.id,\n"
        "  o.amount\n"
        "from orders as o\n"
        "where o.amount > 100\n"
        "  and o.status = 'paid'\n"
    )
    span = match_fragment_lines("orders.amount > 100", original)
    assert span is not None
    start, end = span
    assert start <= 5 <= end
    assert isinstance(start, int) and isinstance(end, int)
    assert start >= 1 and end >= start


def test_match_fragment_lines_no_match() -> None:
    original = "select id from customers\n"
    assert match_fragment_lines("shipments.weight_kg > 50", original) is None


def test_match_fragment_lines_empty_fragment() -> None:
    assert match_fragment_lines("", "select 1") is None
