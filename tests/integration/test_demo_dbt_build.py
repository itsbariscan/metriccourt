"""WP-05 integration acceptance: query every demo mart in Postgres and assert
EVERY headline number in demo/expected_numbers.yml — including the
`verified_by: postgres` entries (`au_local`), which cannot be checked in duckdb.

Requires the demo warehouse to be up and built:
    docker compose -f demo/docker-compose.yml up -d
    dbt build --project-dir demo/dbt --profiles-dir demo/dbt
Run with: pytest -m integration tests/integration/test_demo_dbt_build.py
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

psycopg2 = pytest.importorskip("psycopg2")

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_PATH = ROOT / "demo" / "expected_numbers.yml"

ANALYTICS_SCHEMA = "analytics"

# model -> (period column, value column)
MART_COLUMNS = {
    "fct_revenue": ("revenue_month", "revenue"),
    "rev_ops": ("revenue_month", "revenue"),
    "rev_items": ("revenue_month", "revenue"),
    "rev_growth": ("revenue_month", "revenue"),
    "rev_gross": ("revenue_month", "revenue"),
    "rev_pay": ("revenue_month", "revenue"),
    "fct_active_users": ("activity_day", "active_users"),
    "au_all": ("activity_day", "active_users"),
    "au_evt_join": ("activity_day", "active_users"),
    "au_local": ("activity_day", "active_users"),
    "au_rows": ("activity_day", "active_users"),
    "au_events": ("activity_day", "active_users"),
}

GRAIN_FORMATS = {
    "month": "%Y-%m",
    "day": "%Y-%m-%d",
}


def _load_expected_models() -> dict[str, dict[str, object]]:
    payload = yaml.safe_load(EXPECTED_PATH.read_text(encoding="utf-8"))
    return payload["models"]


def _connect():
    return psycopg2.connect(
        host=os.getenv("METRICCOURT_PG_HOST", "localhost"),
        port=int(os.getenv("METRICCOURT_PG_PORT", "5433")),
        user=os.getenv("METRICCOURT_PG_USER", "metriccourt"),
        password=os.getenv("METRICCOURT_PG_PASSWORD", "metriccourt"),
        dbname=os.getenv("METRICCOURT_PG_DB", "metriccourt"),
        connect_timeout=10,
    )


def _normalize_number(value: object) -> object:
    if isinstance(value, Decimal):
        integral = value.to_integral_value()
        if value == integral:
            return int(integral)
        return float(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _format_period(value: object, grain: str) -> str:
    fmt = GRAIN_FORMATS[grain]
    if isinstance(value, dt.datetime):
        return value.strftime(fmt)
    if isinstance(value, dt.date):
        return value.strftime(fmt)
    raise AssertionError(f"Unexpected period value from Postgres: {value!r}")


def _fetch_numbers(conn, model_name: str, grain: str) -> dict[str, object]:
    period_col, value_col = MART_COLUMNS[model_name]
    sql = (
        f'select "{period_col}", "{value_col}" '
        f'from "{ANALYTICS_SCHEMA}"."{model_name}" order by 1'
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return {
        _format_period(period, grain): _normalize_number(value)
        for period, value in rows
    }


@pytest.fixture(scope="module")
def pg_conn():
    try:
        conn = _connect()
    except psycopg2.OperationalError as exc:  # pragma: no cover - env guard
        pytest.fail(f"Demo Postgres is not reachable: {exc}")
    yield conn
    conn.close()


@pytest.mark.integration
def test_expected_numbers_covers_all_marts() -> None:
    expected = _load_expected_models()
    assert set(expected) == set(MART_COLUMNS)


@pytest.mark.integration
@pytest.mark.parametrize("model_name", sorted(MART_COLUMNS))
def test_demo_mart_matches_expected_numbers(pg_conn, model_name: str) -> None:
    expected = _load_expected_models()
    spec = expected[model_name]

    grain = spec["grain"]
    assert grain in GRAIN_FORMATS, (model_name, grain)

    actual_numbers = _fetch_numbers(pg_conn, model_name, grain)
    expected_numbers = {
        str(period): _normalize_number(value)
        for period, value in spec["numbers"].items()
    }

    assert actual_numbers == expected_numbers, (
        f"{model_name}: expected {expected_numbers}, got {actual_numbers}"
    )
