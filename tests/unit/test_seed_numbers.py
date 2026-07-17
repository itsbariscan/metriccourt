"""WP-04 seed-data acceptance: re-implement each arithmetic-only mart model in
duckdb over the seed CSVs and assert every `verified_by: duckdb` headline number
in demo/expected_numbers.yml, plus divergence from canonicals.

`au_local` (timezone-sensitive) is `verified_by: postgres` and is deliberately
excluded from the duckdb re-implementations. No Postgres, no Docker, no network.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import duckdb
import yaml

ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = ROOT / "demo" / "dbt" / "seeds"
EXPECTED_PATH = ROOT / "demo" / "expected_numbers.yml"

ALL_MODELS = {
    "fct_revenue",
    "rev_ops",
    "rev_items",
    "rev_growth",
    "rev_gross",
    "rev_pay",
    "fct_active_users",
    "au_all",
    "au_evt_join",
    "au_local",
    "au_rows",
    "au_events",
}

REVENUE_VARIANTS = ("rev_ops", "rev_items", "rev_growth", "rev_gross", "rev_pay")
ACTIVE_USER_VARIANTS = ("au_all", "au_evt_join", "au_local", "au_rows", "au_events")

TABLE_SPECS = {
    "orders": (
        "orders.csv",
        """
        CAST(order_id AS INTEGER) AS order_id,
        CAST(customer_id AS INTEGER) AS customer_id,
        CAST(created_at AS TIMESTAMP) AS created_at,
        CAST(paid_at AS TIMESTAMP) AS paid_at,
        status,
        CAST(is_test_order AS BOOLEAN) AS is_test_order,
        CAST(NULLIF(deleted_at, '') AS TIMESTAMP) AS deleted_at,
        CAST(gross_amount AS DECIMAL(18, 2)) AS gross_amount,
        CAST(net_amount AS DECIMAL(18, 2)) AS net_amount,
        CAST(refunded_amount AS DECIMAL(18, 2)) AS refunded_amount
        """,
    ),
    "order_items": (
        "order_items.csv",
        """
        CAST(line_item_id AS INTEGER) AS line_item_id,
        CAST(order_id AS INTEGER) AS order_id,
        CAST(product_id AS INTEGER) AS product_id,
        CAST(quantity AS INTEGER) AS quantity,
        CAST(unit_price AS DECIMAL(18, 2)) AS unit_price,
        CAST(line_amount AS DECIMAL(18, 2)) AS line_amount,
        CAST(net_line_amount AS DECIMAL(18, 2)) AS net_line_amount,
        CAST(is_deleted AS BOOLEAN) AS is_deleted
        """,
    ),
    "payments": (
        "payments.csv",
        """
        CAST(payment_id AS INTEGER) AS payment_id,
        CAST(order_id AS INTEGER) AS order_id,
        CAST(paid_at AS TIMESTAMP) AS paid_at,
        payment_status,
        CAST(amount AS DECIMAL(18, 2)) AS amount,
        CAST(refund_amount AS DECIMAL(18, 2)) AS refund_amount
        """,
    ),
    "users": (
        "users.csv",
        """
        CAST(user_id AS INTEGER) AS user_id,
        CAST(created_at AS TIMESTAMP) AS created_at,
        CAST(last_seen_at AS TIMESTAMP) AS last_seen_at,
        email,
        CAST(is_test_user AS BOOLEAN) AS is_test_user,
        CAST(NULLIF(deleted_at, '') AS TIMESTAMP) AS deleted_at,
        status
        """,
    ),
    "sessions": (
        "sessions.csv",
        """
        CAST(session_id AS INTEGER) AS session_id,
        CAST(user_id AS INTEGER) AS user_id,
        CAST(started_at AS TIMESTAMP) AS started_at,
        CAST(is_bot AS BOOLEAN) AS is_bot,
        CAST(is_deleted AS BOOLEAN) AS is_deleted
        """,
    ),
    "pageviews": (
        "pageviews.csv",
        """
        CAST(pageview_id AS INTEGER) AS pageview_id,
        CAST(session_id AS INTEGER) AS session_id,
        CAST(user_id AS INTEGER) AS user_id,
        CAST(viewed_at AS TIMESTAMP) AS viewed_at,
        url
        """,
    ),
    "user_activity_events": (
        "user_activity_events.csv",
        """
        CAST(event_id AS INTEGER) AS event_id,
        CAST(user_id AS INTEGER) AS user_id,
        CAST(event_at AS TIMESTAMP) AS event_at,
        event_name,
        CAST(is_test_event AS BOOLEAN) AS is_test_event
        """,
    ),
}

# Arithmetic-only re-implementations of the frozen mart spec (all models except
# the timezone-dependent `au_local`, which is verified against Postgres).
MODEL_SQL = {
    "fct_revenue": """
        SELECT
            strftime(date_trunc('month', paid_at), '%Y-%m') AS period,
            SUM(net_amount) AS value
        FROM orders
        WHERE status = 'paid'
          AND is_test_order = false
          AND deleted_at IS NULL
          AND refunded_amount = 0
        GROUP BY 1
        ORDER BY 1
    """,
    "rev_ops": """
        SELECT
            strftime(date_trunc('month', paid_at), '%Y-%m') AS period,
            SUM(net_amount) AS value
        FROM orders
        WHERE status IN ('paid', 'refunded')
          AND deleted_at IS NULL
        GROUP BY 1
        ORDER BY 1
    """,
    "rev_items": """
        SELECT
            strftime(date_trunc('month', o.paid_at), '%Y-%m') AS period,
            SUM(o.net_amount) AS value
        FROM orders AS o
        JOIN order_items AS oi
          ON o.order_id = oi.order_id
        WHERE o.status = 'paid'
          AND o.is_test_order = false
          AND o.deleted_at IS NULL
          AND o.refunded_amount = 0
          AND oi.is_deleted = false
        GROUP BY 1
        ORDER BY 1
    """,
    "rev_growth": """
        SELECT
            strftime(date_trunc('month', created_at), '%Y-%m') AS period,
            SUM(net_amount) AS value
        FROM orders
        WHERE status = 'paid'
          AND is_test_order = false
          AND deleted_at IS NULL
          AND refunded_amount = 0
        GROUP BY 1
        ORDER BY 1
    """,
    "rev_gross": """
        SELECT
            strftime(date_trunc('month', paid_at), '%Y-%m') AS period,
            SUM(gross_amount) AS value
        FROM orders
        WHERE status = 'paid'
          AND is_test_order = false
          AND deleted_at IS NULL
          AND refunded_amount = 0
        GROUP BY 1
        ORDER BY 1
    """,
    "rev_pay": """
        SELECT
            strftime(date_trunc('month', paid_at), '%Y-%m') AS period,
            SUM(amount) AS value
        FROM payments
        WHERE payment_status = 'paid'
          AND refund_amount = 0
        GROUP BY 1
        ORDER BY 1
    """,
    "fct_active_users": """
        SELECT
            strftime(date_trunc('day', s.started_at), '%Y-%m-%d') AS period,
            COUNT(DISTINCT s.user_id) AS value
        FROM sessions AS s
        JOIN users AS u
          ON s.user_id = u.user_id
        WHERE s.is_bot = false
          AND s.is_deleted = false
          AND u.is_test_user = false
          AND u.deleted_at IS NULL
          AND u.status = 'active'
        GROUP BY 1
        ORDER BY 1
    """,
    "au_all": """
        SELECT
            strftime(date_trunc('day', s.started_at), '%Y-%m-%d') AS period,
            COUNT(DISTINCT s.user_id) AS value
        FROM sessions AS s
        JOIN users AS u
          ON s.user_id = u.user_id
        GROUP BY 1
        ORDER BY 1
    """,
    "au_evt_join": """
        SELECT
            strftime(date_trunc('day', s.started_at), '%Y-%m-%d') AS period,
            COUNT(s.user_id) AS value
        FROM sessions AS s
        JOIN users AS u
          ON s.user_id = u.user_id
        JOIN pageviews AS p
          ON s.session_id = p.session_id
        WHERE s.is_bot = false
          AND s.is_deleted = false
          AND u.is_test_user = false
          AND u.deleted_at IS NULL
          AND u.status = 'active'
        GROUP BY 1
        ORDER BY 1
    """,
    "au_rows": """
        SELECT
            strftime(date_trunc('day', s.started_at), '%Y-%m-%d') AS period,
            COUNT(s.session_id) AS value
        FROM sessions AS s
        JOIN users AS u
          ON s.user_id = u.user_id
        WHERE s.is_bot = false
          AND s.is_deleted = false
          AND u.is_test_user = false
          AND u.deleted_at IS NULL
          AND u.status = 'active'
        GROUP BY 1
        ORDER BY 1
    """,
    "au_events": """
        SELECT
            strftime(date_trunc('day', event_at), '%Y-%m-%d') AS period,
            COUNT(DISTINCT user_id) AS value
        FROM user_activity_events
        WHERE is_test_event = false
        GROUP BY 1
        ORDER BY 1
    """,
}


def _quote_path(path: Path) -> str:
    return "'" + path.as_posix().replace("'", "''") + "'"


def _load_expected_models() -> dict[str, dict[str, object]]:
    payload = yaml.safe_load(EXPECTED_PATH.read_text(encoding="utf-8"))
    return payload["models"]


def _connect_with_seed_tables() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(database=":memory:")

    for table_name, (csv_name, select_list) in TABLE_SPECS.items():
        csv_path = SEED_DIR / csv_name
        conn.execute(
            f"""
            CREATE TABLE {table_name} AS
            SELECT
                {select_list}
            FROM read_csv_auto(
                {_quote_path(csv_path)},
                header=true,
                all_varchar=true
            )
            """
        )

    return conn


def _normalize_number(value: object) -> object:
    if isinstance(value, Decimal):
        integral = value.to_integral_value()
        if value == integral:
            return int(integral)
        return float(value)

    if isinstance(value, float) and value.is_integer():
        return int(value)

    return value


def _numbers_for_query(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
) -> dict[str, object]:
    rows = conn.execute(sql).fetchall()
    return {str(period): _normalize_number(value) for period, value in rows}


def test_expected_file_covers_all_twelve_models() -> None:
    expected = _load_expected_models()

    assert set(expected) == ALL_MODELS

    for model_name, spec in expected.items():
        assert spec["verified_by"] in {"duckdb", "postgres"}, model_name
        assert isinstance(spec["numbers"], dict), model_name
        for period in spec["numbers"]:
            assert isinstance(period, str), (model_name, period)

    assert expected["au_local"]["verified_by"] == "postgres"


def test_duckdb_verified_seed_numbers() -> None:
    expected = _load_expected_models()
    duckdb_model_names = {
        model_name
        for model_name, spec in expected.items()
        if spec["verified_by"] == "duckdb"
    }

    assert duckdb_model_names == set(MODEL_SQL)

    conn = _connect_with_seed_tables()
    try:
        for model_name in sorted(duckdb_model_names):
            computed = _numbers_for_query(conn, MODEL_SQL[model_name])
            assert computed == expected[model_name]["numbers"], model_name
    finally:
        conn.close()


def test_canonical_revenue_acceptance_number() -> None:
    conn = _connect_with_seed_tables()
    try:
        computed = _numbers_for_query(conn, MODEL_SQL["fct_revenue"])
        assert computed == {
            "2024-01": 150,
            "2024-02": 215,
        }
    finally:
        conn.close()


def test_every_divergent_headline_differs_from_its_canonical() -> None:
    expected = _load_expected_models()

    canonical_revenue = expected["fct_revenue"]["numbers"]
    for model_name in REVENUE_VARIANTS:
        assert expected[model_name]["numbers"] != canonical_revenue, model_name

    canonical_active_users = expected["fct_active_users"]["numbers"]
    for model_name in ACTIVE_USER_VARIANTS:
        assert expected[model_name]["numbers"] != canonical_active_users, model_name
