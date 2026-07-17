"""Real-world hardening regression tests (WP-10 GitLab sweep follow-up).

Each test pins one failure class found by ``scripts/realworld_smoke.py`` over
GitLab's archived production manifest, with fixtures trimmed from the real
compiled SQL of the models that surfaced it:

  #1  ``t.*`` qualified-star projection crashed the pipeline with a bare
      ``AssertionError`` (positional ``GROUP BY`` over an unexpandable star).
  #2  the dbt import-CTE pattern (a CTE named after the qualified physical
      table it reads from) was misread as a recursive / self-referencing CTE.
  #3  a column that a partial schema cannot resolve failed the whole model
      instead of degrading to a lower-confidence normalization.
"""

from __future__ import annotations

from metriccourt.analysis.normalize import BailOut, NormalizedTree, normalize

DIALECT = "snowflake"


# ---------------------------------------------------------------------------
# #1 — qualified star projection (``t.*``) must never crash

# Trimmed from model.gitlab_snowflake.gitlab_dotcom_saml_providers_xf: a
# qualified star plus aggregates grouped by positional references, where the
# star expands over an undocumented upstream so its width is unknown.
_SAML_STAR_POSITIONAL_GROUP_BY = """
WITH saml_providers AS (
    SELECT * FROM "PROD".legacy.gitlab_dotcom_saml_providers
), joined AS (
    SELECT
        saml_providers.*,
        COUNT(DISTINCT user_id) AS saml_provider_user_count
    FROM saml_providers
    GROUP BY 1
)
SELECT * FROM joined
"""


def test_qualified_star_positional_group_by_does_not_crash() -> None:
    result = normalize(_SAML_STAR_POSITIONAL_GROUP_BY, DIALECT, None)
    # Honest outcome: a controlled BailOut, never an escaping AssertionError.
    assert isinstance(result, BailOut)
    assert "qualify failed" in result.reason.lower()
    # The taxonomy reason stays human-readable — no sqlglot class repr leaks.
    assert "class" not in result.reason.lower()


def test_plain_qualified_star_projection_normalizes() -> None:
    result = normalize(
        'SELECT src.* FROM "PROD".legacy.gitlab_dotcom_saml_providers AS src',
        DIALECT,
        None,
    )
    assert isinstance(result, NormalizedTree)
    assert result.normalized_sql


# ---------------------------------------------------------------------------
# #2 — dbt import-CTE pattern is not a recursive CTE

# Trimmed from model.gitlab_snowflake.mart_event_user_daily: the CTE is named
# after the fully-qualified physical table it selects from. Shared base name,
# not a self-reference.
_IMPORT_CTE_PATTERN = """
WITH dim_namespace AS (
    SELECT * FROM "PROD".common.dim_namespace
), fact AS (
    SELECT dim_namespace.dim_namespace_id FROM dim_namespace
)
SELECT * FROM fact
"""


def test_import_cte_named_after_qualified_table_is_not_recursive() -> None:
    result = normalize(_IMPORT_CTE_PATTERN, DIALECT, None)
    assert isinstance(result, NormalizedTree), getattr(result, "reason", None)
    assert result.normalized_sql


def test_explicit_with_recursive_still_bails() -> None:
    result = normalize(
        "WITH RECURSIVE t AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM t) "
        "SELECT n FROM t",
        "postgres",
        None,
    )
    assert isinstance(result, BailOut)
    assert "recursive" in result.reason.lower()


def test_bare_self_reference_still_bails() -> None:
    # A bare (unqualified) table reference matching the CTE name is a genuine
    # self-reference — must still bail even without the RECURSIVE keyword.
    result = normalize("WITH t AS (SELECT id FROM t) SELECT id FROM t", "postgres", None)
    assert isinstance(result, BailOut)
    assert "recursive" in result.reason.lower()


# ---------------------------------------------------------------------------
# #3 — partial-schema tolerance: degrade, don't fail the whole model

# Trimmed from model.gitlab_snowflake.mart_crm_account_id: an import CTE reads
# a column the schema does not document.
_PARTIAL_SCHEMA_SQL = """
WITH scores AS (
    SELECT crm_account_id, pte_score
    FROM "PROD".ws.model_scores
    WHERE latest_pte_score = TRUE
)
SELECT scores.crm_account_id AS id, pte_score AS pte_value FROM scores
"""

# The physical table is documented, but not the columns the CTE selects.
_PARTIAL_SCHEMA = {'"PROD".ws.model_scores': {"unrelated_col": "int"}}


def test_partial_schema_degrades_to_partial_confidence() -> None:
    result = normalize(_PARTIAL_SCHEMA_SQL, DIALECT, _PARTIAL_SCHEMA)
    # Before: BailOut "Column 'CRM_ACCOUNT_ID' could not be resolved".
    assert isinstance(result, NormalizedTree), getattr(result, "reason", None)
    assert result.normalized_sql
    # Honesty: the model is flagged lower-trust, not silently promoted.
    assert result.confidence == "partial"


def test_full_schema_stays_full_confidence() -> None:
    result = normalize("SELECT id FROM orders", "postgres", {"orders": {"id": "int"}})
    assert isinstance(result, NormalizedTree)
    assert result.confidence == "full"
