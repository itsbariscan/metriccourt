"""WP-13 integration: live write-back against the DataHub quickstart GMS.

Run with: ``pytest -m integration tests/integration/test_datahub_writeback.py``

Asserts, against http://localhost:8080 (no-auth quickstart):

- write_verdict twice -> the second run reports zero aspect changes;
- term / tags / doc block / structured props re-read equal after both runs;
- the doc block survives a pre-existing editable description and a
  pre-existing tag (sentinel replace / merge only, never overwrite).

The test seeds its own throwaway datasets (`metriccourt_wp13` database) so it
never depends on demo ingestion state.
"""

from __future__ import annotations

import os

import pytest
import requests

pytestmark = pytest.mark.integration

GMS = os.environ.get("DATAHUB_GMS_URL", "http://localhost:8080")

datahub = pytest.importorskip("datahub", reason="acryl-datahub not installed")


def _gms_healthy() -> bool:
    try:
        return requests.get(f"{GMS}/health", timeout=5).status_code == 200
    except requests.RequestException:
        return False


if not _gms_healthy():  # pragma: no cover - environment guard
    pytest.skip(f"DataHub GMS not reachable at {GMS}", allow_module_level=True)

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.rest_emitter import DatahubRestEmitter
from datahub.ingestion.graph.client import DataHubGraph, DatahubClientConfig
from datahub.metadata.schema_classes import (
    DatasetPropertiesClass,
    EditableDatasetPropertiesClass,
    GlobalTagsClass,
    GlossaryTermInfoClass,
    GlossaryTermsClass,
    StructuredPropertiesClass,
    TagAssociationClass,
    TagPropertiesClass,
)

from metriccourt.datahub import urns
from metriccourt.datahub.writeback import DataHubWriteback, SENTINEL_END, sentinel_start
from metriccourt.domain import (
    AssetVerdict,
    DiffFinding,
    LineageInfo,
    MetricAsset,
    MetricSpec,
    MetricVerdict,
    Pattern,
    ReasonCode,
    SqlSemantics,
    VerdictStatus,
)

METRIC = "wp13_itest_metric"
RUN_ID = "wp13-itest"
DATABASE = "metriccourt_wp13"
SCHEMA = "itest"
CANONICAL_TABLE = "wp13_canonical"
DIVERGENT_TABLE = "wp13_divergent"

CANONICAL_URN = urns.postgres_dataset_urn(CANONICAL_TABLE, schema=SCHEMA, database=DATABASE)
DIVERGENT_URN = urns.postgres_dataset_urn(DIVERGENT_TABLE, schema=SCHEMA, database=DATABASE)
TERM_URN = urns.glossary_term_urn(f"MetricCourt.{METRIC}")
PREEXISTING_TAG_URN = urns.tag_urn("wp13_preexisting")
PREEXISTING_DESCRIPTION = "Human curated notes. Keep me."
CANONICAL_SQL = "SELECT sum(amount) AS wp13 FROM payments WHERE status = 'ok'"


def _make_asset(name: str, urn: str) -> MetricAsset:
    return MetricAsset(
        asset_id=f"model.wp13.{name}",
        name=name,
        datahub_urn=urn,
        dbt_unique_id=f"model.wp13.{name}",
        sql_path=None,
        compiled_sql=CANONICAL_SQL,
        dialect="postgres",
        lineage=LineageInfo(leaf_sources=("raw.payments",)),
        meta={},
    )


def _make_verdict() -> MetricVerdict:
    canonical = _make_asset(CANONICAL_TABLE, CANONICAL_URN)
    divergent = _make_asset(DIVERGENT_TABLE, DIVERGENT_URN)
    semantics = SqlSemantics(
        asset=canonical,
        parse_ok=True,
        parse_error=None,
        normalized_sql=CANONICAL_SQL.lower(),
        source_tables=("payments",),
        table_aliases={},
        joins=(),
        filters=(),
        aggregates=(),
        time_dimensions=(),
        group_by_keys=(),
        select_aliases=("wp13",),
    )
    finding = DiffFinding(
        finding_id="wp13-f1",
        pattern=Pattern.P1_FILTER,
        reason_code=ReasonCode.P1_FILTER_MISSING,
        severity="high",
        confidence="proven",
        canonical_asset_id=canonical.asset_id,
        candidate_asset_id=divergent.asset_id,
        canonical_fragment="status = 'ok'",
        candidate_fragment=None,
        canonical_lines=None,
        candidate_lines=None,
        details={},
        deterministic_summary="candidate drops the required status filter",
    )
    return MetricVerdict(
        metric=MetricSpec(
            name=METRIC,
            owner="wp13@metriccourt.local",
            canonical_asset_name=CANONICAL_TABLE,
            grain="month",
            required_filter_concepts=("status",),
        ),
        canonical_asset=canonical,
        canonical_semantics=semantics,
        asset_verdicts=(
            AssetVerdict(
                asset=divergent, status=VerdictStatus.DIVERGENT, findings=(finding,)
            ),
        ),
        canonical_definition_markdown=(
            f"# Canonical definition: `{METRIC}`\n\n```sql\n{CANONICAL_SQL}\n```\n"
        ),
        canonical_sql=CANONICAL_SQL,
    )


@pytest.fixture(scope="module")
def graph() -> DataHubGraph:
    return DataHubGraph(DatahubClientConfig(server=GMS))


@pytest.fixture(scope="module")
def seeded_env(graph: DataHubGraph) -> None:
    """Reset throwaway datasets to a known pre-writeback state."""
    emitter = DatahubRestEmitter(gms_server=GMS)
    emitter.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=PREEXISTING_TAG_URN,
            aspect=TagPropertiesClass(name="wp13_preexisting", description="pre-seeded"),
        )
    )
    for urn, table in ((CANONICAL_URN, CANONICAL_TABLE), (DIVERGENT_URN, DIVERGENT_TABLE)):
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=urn,
                aspect=DatasetPropertiesClass(
                    name=table,
                    qualifiedName=f"{DATABASE}.{SCHEMA}.{table}",
                    description="WP-13 integration throwaway dataset.",
                ),
            )
        )
        # reset tags to just the pre-existing one (proves MERGE, resets prior runs)
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=urn,
                aspect=GlobalTagsClass(
                    tags=[TagAssociationClass(tag=PREEXISTING_TAG_URN)]
                ),
            )
        )
    # reset editable description on the divergent asset to plain human text
    emitter.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=DIVERGENT_URN,
            aspect=EditableDatasetPropertiesClass(description=PREEXISTING_DESCRIPTION),
        )
    )


@pytest.fixture(scope="module")
def results(seeded_env: None) -> tuple:
    verdict = _make_verdict()
    writer = DataHubWriteback(datahub_url=GMS)
    writer.ensure_structured_property_definitions()
    first = writer.write_verdict(verdict, RUN_ID, dry_run=False)
    second = writer.write_verdict(verdict, RUN_ID, dry_run=False)
    return verdict, first, second


def test_first_run_writes_and_reports_urns(results: tuple) -> None:
    _verdict, first, _second = results
    assert first.attempted is True
    assert first.errors == (), first.errors
    assert first.glossary_term_urn == TERM_URN
    # seeding reset tags + description, so both datasets must have been mutated
    assert CANONICAL_URN in first.updated_asset_urns
    assert DIVERGENT_URN in first.updated_asset_urns


def test_second_identical_run_is_a_noop(results: tuple) -> None:
    _verdict, _first, second = results
    assert second.attempted is True
    assert second.errors == (), second.errors
    assert second.updated_asset_urns == ()


def test_glossary_term_round_trips(results: tuple, graph: DataHubGraph) -> None:
    verdict, _first, _second = results
    info = graph.get_aspect(TERM_URN, GlossaryTermInfoClass)
    assert info is not None
    assert info.definition == verdict.canonical_definition_markdown
    assert dict(info.customProperties or {}) == {
        "metriccourt_run_id": RUN_ID,
        "metriccourt_metric": METRIC,
    }
    terms = graph.get_aspect(CANONICAL_URN, GlossaryTermsClass)
    assert terms is not None and TERM_URN in {t.urn for t in terms.terms}


def test_tags_merged_not_overwritten(results: tuple, graph: DataHubGraph) -> None:
    canonical_tags = graph.get_aspect(CANONICAL_URN, GlobalTagsClass)
    canonical_present = {t.tag for t in canonical_tags.tags} if canonical_tags else set()
    assert {urns.tag_urn("metric_canonical"), PREEXISTING_TAG_URN} <= canonical_present

    divergent_tags = graph.get_aspect(DIVERGENT_URN, GlobalTagsClass)
    divergent_present = {t.tag for t in divergent_tags.tags} if divergent_tags else set()
    assert {
        urns.tag_urn("metric_nonconforming"),
        urns.tag_urn("mc_p1_filter"),
        PREEXISTING_TAG_URN,
    } <= divergent_present


def test_structured_properties_round_trip(results: tuple, graph: DataHubGraph) -> None:
    verdict, _first, _second = results
    aspect = graph.get_aspect(CANONICAL_URN, StructuredPropertiesClass)
    assert aspect is not None
    values = {p.propertyUrn: list(p.values) for p in aspect.properties}
    assert values[urns.structured_property_urn("metriccourt.canonical_sql")] == [
        verdict.canonical_sql
    ]
    assert values[urns.structured_property_urn("metriccourt.owner")] == [
        "wp13@metriccourt.local"
    ]
    assert values[urns.structured_property_urn("metriccourt.grain")] == ["month"]
    assert values[urns.structured_property_urn("metriccourt.required_filters")] == [
        '["status"]'
    ]
    assert values[urns.structured_property_urn("metriccourt.source_assets")] == [
        '["raw.payments"]'
    ]


def test_doc_block_survives_preexisting_description(
    results: tuple, graph: DataHubGraph
) -> None:
    aspect = graph.get_aspect(DIVERGENT_URN, EditableDatasetPropertiesClass)
    assert aspect is not None and aspect.description is not None
    description = aspect.description

    # pre-existing human text preserved outside the sentinels
    assert description.startswith(PREEXISTING_DESCRIPTION)
    # exactly one sentinel block
    assert description.count(sentinel_start(METRIC)) == 1
    assert description.count(SENTINEL_END) == 1
    # first content line inside the block is the NON-CONFORMING banner
    block_lines = description.split(sentinel_start(METRIC), 1)[1].splitlines()
    assert block_lines[1] == (
        f"NON-CONFORMING for {METRIC} reporting — use {CANONICAL_TABLE} "
        f"(see glossary term {TERM_URN})"
    )
