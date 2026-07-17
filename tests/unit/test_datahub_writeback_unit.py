"""WP-13 unit tests: URN mapping, sentinel merge, offline dry-run plan.

Pure URN tests always run; everything touching the adapter/write-back modules
skips when acryl-datahub is not installed (CI runs without the [datahub]
extra).
"""

from __future__ import annotations

import pytest

from metriccourt.datahub import urns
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

# ---------------------------------------------------------------------------
# urns.py (pure — no SDK required)


def test_postgres_dataset_urn_matches_frozen_recipe_format() -> None:
    # Format frozen by WP-01 (see docs/deferred.md WP-01 assertion URN).
    assert urns.postgres_dataset_urn("placeholder_check") == (
        "urn:li:dataset:(urn:li:dataPlatform:postgres,"
        "metriccourt.metriccourt.analytics.placeholder_check,DEV)"
    )


def test_dbt_dataset_urn_uses_dbt_platform_and_same_instance() -> None:
    assert urns.dbt_dataset_urn("fct_revenue") == (
        "urn:li:dataset:(urn:li:dataPlatform:dbt,"
        "metriccourt.metriccourt.analytics.fct_revenue,DEV)"
    )


def test_simple_urn_builders() -> None:
    assert urns.glossary_term_urn("MetricCourt.revenue") == (
        "urn:li:glossaryTerm:MetricCourt.revenue"
    )
    assert urns.tag_urn("metric_canonical") == "urn:li:tag:metric_canonical"
    assert urns.structured_property_urn("metriccourt.canonical_sql") == (
        "urn:li:structuredProperty:metriccourt.canonical_sql"
    )
    # urn passthrough
    assert urns.tag_urn("urn:li:tag:x") == "urn:li:tag:x"


def _asset(name: str, datahub_urn: str | None = None, meta: dict | None = None) -> MetricAsset:
    return MetricAsset(
        asset_id=f"model.demo.{name}",
        name=name,
        datahub_urn=datahub_urn,
        dbt_unique_id=f"model.demo.{name}",
        sql_path=None,
        compiled_sql=f"select 1 as {name}",
        dialect="postgres",
        lineage=LineageInfo(),
        meta=meta or {},
    )


def test_dataset_urn_for_asset_prefers_explicit_urn_then_convention() -> None:
    explicit = "urn:li:dataset:(urn:li:dataPlatform:postgres,x.y.z.t,DEV)"
    assert urns.dataset_urn_for_asset(_asset("rev_ops", datahub_urn=explicit)) == explicit
    assert urns.dataset_urn_for_asset(_asset("rev_ops")) == urns.postgres_dataset_urn(
        "rev_ops"
    )
    assert urns.dataset_urn_for_asset(
        _asset("rev_ops", meta={"metriccourt_schema": "marts"})
    ) == urns.postgres_dataset_urn("rev_ops", schema="marts")


# ---------------------------------------------------------------------------
# sentinel merge + dry-run (need acryl-datahub importable)


def _writeback_modules():
    pytest.importorskip("datahub")
    from metriccourt.datahub import client as client_mod
    from metriccourt.datahub import writeback as writeback_mod

    return client_mod, writeback_mod


def _verdict() -> MetricVerdict:
    canonical = _asset("fct_revenue")
    divergent = _asset("rev_ops")
    semantics = SqlSemantics(
        asset=canonical,
        parse_ok=True,
        parse_error=None,
        normalized_sql="select 1",
        source_tables=(),
        table_aliases={},
        joins=(),
        filters=(),
        aggregates=(),
        time_dimensions=(),
        group_by_keys=(),
        select_aliases=(),
    )
    finding = DiffFinding(
        finding_id="f1",
        pattern=Pattern.P1_FILTER,
        reason_code=ReasonCode.P1_FILTER_MISSING,
        severity="high",
        confidence="proven",
        canonical_asset_id=canonical.asset_id,
        candidate_asset_id=divergent.asset_id,
        canonical_fragment=None,
        candidate_fragment=None,
        canonical_lines=None,
        candidate_lines=None,
        details={},
        deterministic_summary="missing status filter",
    )
    return MetricVerdict(
        metric=MetricSpec(
            name="revenue",
            owner="owner@example.com",
            canonical_asset_name="fct_revenue",
            grain="month",
            required_filter_concepts=("status",),
        ),
        canonical_asset=canonical,
        canonical_semantics=semantics,
        asset_verdicts=(
            AssetVerdict(asset=divergent, status=VerdictStatus.DIVERGENT, findings=(finding,)),
        ),
        canonical_definition_markdown="# Canonical definition: `revenue`\n",
        canonical_sql="select 1 as revenue",
    )


def test_merge_sentinel_block_append_replace_idempotent() -> None:
    client_mod, writeback_mod = _writeback_modules()
    block = "\n".join(
        [
            "<!-- metriccourt:start metric=revenue -->",
            "NON-CONFORMING for revenue reporting — use fct_revenue",
            "<!-- metriccourt:end -->",
        ]
    )
    # append preserves pre-existing text
    merged = client_mod.merge_sentinel_block("Human notes.", block)
    assert merged.startswith("Human notes.")
    assert merged.endswith(block)
    # idempotent
    assert client_mod.merge_sentinel_block(merged, block) == merged
    # replace-between updates in place without duplicating
    block2 = block.replace("use fct_revenue", "use fct_revenue_v2")
    merged2 = client_mod.merge_sentinel_block(merged, block2)
    assert merged2.count("<!-- metriccourt:start metric=revenue -->") == 1
    assert "fct_revenue_v2" in merged2
    assert merged2.startswith("Human notes.")
    # empty existing -> just the block
    assert client_mod.merge_sentinel_block("", block) == block


def test_doc_block_first_content_line_and_sentinels() -> None:
    _client_mod, writeback_mod = _writeback_modules()
    verdict = _verdict()
    block = writeback_mod.build_doc_block(
        "revenue",
        "fct_revenue",
        "urn:li:glossaryTerm:MetricCourt.revenue",
        verdict.asset_verdicts[0],
    )
    lines = block.splitlines()
    assert lines[0] == "<!-- metriccourt:start metric=revenue -->"
    assert lines[1] == (
        "NON-CONFORMING for revenue reporting — use fct_revenue "
        "(see glossary term urn:li:glossaryTerm:MetricCourt.revenue)"
    )
    assert lines[-1] == "<!-- metriccourt:end -->"
    assert any("P1_FILTER_MISSING" in line for line in lines)


def test_dry_run_prints_batch_and_writes_nothing(capsys: pytest.CaptureFixture) -> None:
    _client_mod, writeback_mod = _writeback_modules()
    # Bogus URL: dry run must never touch the network or build a client.
    writer = writeback_mod.DataHubWriteback(datahub_url="http://127.0.0.1:1")
    result = writer.write_verdict(_verdict(), run_id="unit-run", dry_run=True)

    assert result.attempted is False
    assert result.updated_asset_urns == ()
    assert result.errors == ()
    assert result.glossary_term_urn == "urn:li:glossaryTerm:MetricCourt.revenue"
    assert result.canonical_tag_urn == "urn:li:tag:metric_canonical"
    assert result.nonconforming_tag_urn == "urn:li:tag:metric_nonconforming"
    assert writer._client_instance is None  # no client was ever constructed

    out = capsys.readouterr().out
    assert "revenue" in out
    assert "rev_ops" in out
    assert "metriccourt.canonical_sql" in out
    assert "mc_p1_filter" in out
    assert "nothing written (dry run)" in out


def test_plan_covers_all_five_structured_properties() -> None:
    _client_mod, writeback_mod = _writeback_modules()
    plan = writeback_mod.DataHubWriteback().build_plan(_verdict(), run_id="unit-run")
    names = {name for name, _value in plan.structured_property_values}
    assert names == {
        "metriccourt.canonical_sql",
        "metriccourt.owner",
        "metriccourt.grain",
        "metriccourt.required_filters",
        "metriccourt.source_assets",
    }
    # divergent asset gets nonconforming + pattern tag, canonical gets canonical tag
    attaches = {tag for _urn, tag in plan.tag_attaches}
    assert attaches == {
        "urn:li:tag:metric_canonical",
        "urn:li:tag:metric_nonconforming",
        "urn:li:tag:mc_p1_filter",
    }
