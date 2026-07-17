"""ALL DataHub URN construction/mapping for MetricCourt, quarantined here.

Conventions (frozen by WP-01 recipes in ``demo/recipes/*.yml``):

- ``platform_instance`` is exactly ``metriccourt`` for BOTH the postgres and
  the dbt platform — sibling resolution silently breaks otherwise.
- ``env`` is ``DEV``.
- Dataset names are ``<platform_instance>.<database>.<schema>.<table>``, e.g.
  ``urn:li:dataset:(urn:li:dataPlatform:postgres,metriccourt.metriccourt.analytics.fct_revenue,DEV)``.

This module is pure string construction — it must not import acryl-datahub —
so dry-run planning and unit tests work without the SDK installed.
"""

from __future__ import annotations

from metriccourt.domain import MetricAsset

PLATFORM_INSTANCE = "metriccourt"
ENV = "DEV"
DEFAULT_DATABASE = "metriccourt"
DEFAULT_SCHEMA = "analytics"

POSTGRES_PLATFORM = "postgres"
DBT_PLATFORM = "dbt"


def dataset_urn(platform: str, name: str, env: str = ENV) -> str:
    """Raw dataset URN from an already-fully-qualified dataset name."""
    return f"urn:li:dataset:(urn:li:dataPlatform:{platform},{name},{env})"


def postgres_dataset_urn(
    table: str,
    schema: str = DEFAULT_SCHEMA,
    database: str = DEFAULT_DATABASE,
    platform_instance: str = PLATFORM_INSTANCE,
    env: str = ENV,
) -> str:
    """URN of a physical postgres table as ingested by demo/recipes/postgres.yml."""
    return dataset_urn(
        POSTGRES_PLATFORM, f"{platform_instance}.{database}.{schema}.{table}", env
    )


def dbt_dataset_urn(
    model_name: str,
    schema: str = DEFAULT_SCHEMA,
    database: str = DEFAULT_DATABASE,
    platform_instance: str = PLATFORM_INSTANCE,
    env: str = ENV,
) -> str:
    """URN of a dbt model node as ingested by demo/recipes/dbt.yml."""
    return dataset_urn(
        DBT_PLATFORM, f"{platform_instance}.{database}.{schema}.{model_name}", env
    )


def dataset_urn_for_asset(asset: MetricAsset) -> str:
    """Map a MetricAsset to the dataset URN MetricCourt writes to.

    Preference order:

    1. an explicit ``asset.datahub_urn`` (already resolved upstream);
    2. ``metriccourt_database`` / ``metriccourt_schema`` overrides in
       ``asset.meta``;
    3. the demo-warehouse convention: postgres platform,
       ``metriccourt.metriccourt.analytics.<asset name>``.

    The write-back targets the *physical* postgres dataset (the lineage and
    search target per docs/writepath_spike.md), not the dbt node.
    """
    if asset.datahub_urn:
        return asset.datahub_urn
    database = str(asset.meta.get("metriccourt_database") or DEFAULT_DATABASE)
    schema = str(asset.meta.get("metriccourt_schema") or DEFAULT_SCHEMA)
    return postgres_dataset_urn(asset.name, schema=schema, database=database)


def glossary_term_urn(term_id: str) -> str:
    """URN of a glossary term, e.g. ``MetricCourt.revenue``."""
    if term_id.startswith("urn:"):
        return term_id
    return f"urn:li:glossaryTerm:{term_id}"


def tag_urn(tag_id: str) -> str:
    if tag_id.startswith("urn:"):
        return tag_id
    return f"urn:li:tag:{tag_id}"


def structured_property_urn(qualified_name: str) -> str:
    if qualified_name.startswith("urn:"):
        return qualified_name
    return f"urn:li:structuredProperty:{qualified_name}"
