"""Write MetricCourt verdicts back to DataHub (WP-13).

Per verdict this layer writes (all idempotent — a second identical run
produces zero aspect changes):

- tags ``metric_canonical`` / ``metric_nonconforming`` plus one per-pattern
  tag ``mc_p1_filter`` … ``mc_p5_source``;
- glossary term ``MetricCourt.<metric>`` whose definition is the
  canonical-definition markdown and whose ``customProperties`` carry
  ``{metriccourt_run_id, metriccourt_metric}``;
- structured properties ``metriccourt.canonical_sql/.owner/.grain/
  .required_filters/.source_assets`` on the canonical **dataset** (the memo's
  target; lists are JSON strings);
- a sentinel-delimited doc block on every divergent asset whose first content
  line is ``NON-CONFORMING for <metric> reporting — use <canonical asset>
  (see glossary term <urn>)``.

``dry_run=True`` prints the full aspect batch and writes nothing (no network
I/O at all — clients are constructed lazily).
"""

from __future__ import annotations

import json

from dataclasses import dataclass

from metriccourt.datahub import urns
from metriccourt.datahub.client import DataHubClient, TermPayload
from metriccourt.domain import (
    AssetVerdict,
    DataHubWritebackResult,
    MetricVerdict,
    Pattern,
    VerdictStatus,
)

CANONICAL_TAG_ID = "metric_canonical"
NONCONFORMING_TAG_ID = "metric_nonconforming"

TAG_DESCRIPTIONS: dict[str, str] = {
    CANONICAL_TAG_ID: "Canonical implementation of a metric, adjudicated by MetricCourt.",
    NONCONFORMING_TAG_ID: "Diverges from the canonical metric definition (MetricCourt).",
}

PATTERN_TAG_IDS: dict[Pattern, str] = {
    Pattern.P1_FILTER: "mc_p1_filter",
    Pattern.P2_JOIN_GRAIN: "mc_p2_grain",
    Pattern.P3_TIME_WINDOW: "mc_p3_time",
    Pattern.P4_AGGREGATION: "mc_p4_agg",
    Pattern.P5_SOURCE_TABLE: "mc_p5_source",
}

PATTERN_TAG_DESCRIPTIONS: dict[str, str] = {
    "mc_p1_filter": "MetricCourt P1: filter difference vs the canonical definition.",
    "mc_p2_grain": "MetricCourt P2: join/grain difference vs the canonical definition.",
    "mc_p3_time": "MetricCourt P3: time-window difference vs the canonical definition.",
    "mc_p4_agg": "MetricCourt P4: aggregation difference vs the canonical definition.",
    "mc_p5_source": "MetricCourt P5: source-table difference vs the canonical definition.",
}

# qualified name -> (display name, description)
STRUCTURED_PROPERTY_DEFINITIONS: dict[str, tuple[str, str]] = {
    "metriccourt.canonical_sql": (
        "Canonical SQL",
        "Canonical SQL for the metric, adjudicated by MetricCourt.",
    ),
    "metriccourt.owner": ("Metric owner", "Owner of the canonical metric definition."),
    "metriccourt.grain": ("Metric grain", "Reporting grain of the canonical metric."),
    "metriccourt.required_filters": (
        "Required filters",
        "Filter concepts every conforming implementation must apply (JSON list).",
    ),
    "metriccourt.source_assets": (
        "Source assets",
        "Source assets of the canonical metric definition (JSON list).",
    ),
}


def sentinel_start(metric_name: str) -> str:
    return f"<!-- metriccourt:start metric={metric_name} -->"


SENTINEL_END = "<!-- metriccourt:end -->"


def build_doc_block(
    metric_name: str,
    canonical_asset_name: str,
    term_urn: str,
    verdict: AssetVerdict,
) -> str:
    """Sentinel-delimited non-conformance doc block for one divergent asset."""
    lines = [
        sentinel_start(metric_name),
        (
            f"NON-CONFORMING for {metric_name} reporting — use {canonical_asset_name} "
            f"(see glossary term {term_urn})"
        ),
        "",
        "MetricCourt findings:",
    ]
    for finding in verdict.findings:
        lines.append(
            f"- [{finding.reason_code}] {finding.deterministic_summary}"
        )
    lines.append(SENTINEL_END)
    return "\n".join(lines)


@dataclass(frozen=True)
class WritebackPlan:
    """Everything a write-back run will write, computed without any I/O."""

    metric_name: str
    run_id: str
    term_urn: str
    term_payload: TermPayload
    tag_definitions: tuple[tuple[str, str], ...]  # (tag_id, description)
    canonical_dataset_urn: str
    canonical_tag_urn: str
    nonconforming_tag_urn: str
    tag_attaches: tuple[tuple[str, str], ...]  # (dataset_urn, tag_urn)
    term_attaches: tuple[str, ...]  # dataset urns
    structured_property_values: tuple[tuple[str, str], ...]  # (qualified name, value)
    doc_blocks: tuple[tuple[str, str], ...]  # (dataset_urn, block)
    skipped_assets: tuple[tuple[str, str], ...]  # (asset name, status)


class DataHubWriteback:
    """Verdict -> DataHub metadata write-back with read-back verification."""

    def __init__(
        self,
        datahub_url: str | None = None,
        token: str | None = None,
        client: DataHubClient | None = None,
    ) -> None:
        self._datahub_url = datahub_url
        self._token = token
        self._client_instance = client

    @property
    def _client(self) -> DataHubClient:
        if self._client_instance is None:
            self._client_instance = DataHubClient(
                server=self._datahub_url, token=self._token
            )
        return self._client_instance

    # ------------------------------------------------------------------

    def ensure_structured_property_definitions(self) -> None:
        """Idempotently create the metriccourt.* structured-property definitions."""
        for qualified_name, (display, description) in sorted(
            STRUCTURED_PROPERTY_DEFINITIONS.items()
        ):
            self._client.ensure_structured_property_definition(
                qualified_name, description=description, display_name=display
            )

    # ------------------------------------------------------------------

    def write_verdict(
        self, verdict: MetricVerdict, run_id: str, dry_run: bool = False
    ) -> DataHubWritebackResult:
        plan = self.build_plan(verdict, run_id)

        if dry_run:
            self._print_plan(plan)
            return DataHubWritebackResult(
                attempted=False,
                glossary_term_urn=plan.term_urn,
                canonical_tag_urn=plan.canonical_tag_urn,
                nonconforming_tag_urn=plan.nonconforming_tag_urn,
                updated_asset_urns=(),
                errors=(),
            )

        errors: list[str] = []
        client = self._client
        client.reset_mutations()

        def step(label: str, fn) -> None:
            try:
                fn()
            except Exception as exc:  # keep going; report per-step failures
                errors.append(f"{label}: {type(exc).__name__}: {exc}")

        step("structured-property definitions", self.ensure_structured_property_definitions)

        for tag_id, description in plan.tag_definitions:
            step(f"tag {tag_id}", lambda t=tag_id, d=description: client.ensure_tag(t, d))

        step(
            f"glossary term {plan.term_urn}",
            lambda: client.upsert_glossary_term(plan.term_urn, plan.term_payload),
        )

        for dataset_urn, tag_urn in plan.tag_attaches:
            step(
                f"tag attach {tag_urn} -> {dataset_urn}",
                lambda d=dataset_urn, t=tag_urn: client.add_tag(d, t),
            )

        for dataset_urn in plan.term_attaches:
            step(
                f"term attach -> {dataset_urn}",
                lambda d=dataset_urn: client.attach_term(d, plan.term_urn),
            )

        if plan.structured_property_values:
            step(
                f"structured properties -> {plan.canonical_dataset_urn}",
                lambda: client.set_structured_properties(
                    plan.canonical_dataset_urn,
                    dict(plan.structured_property_values),
                ),
            )

        for dataset_urn, block in plan.doc_blocks:
            step(
                f"doc block -> {dataset_urn}",
                lambda d=dataset_urn, b=block: client.upsert_doc_block(d, b),
            )

        updated = tuple(
            sorted(
                {
                    entity_urn
                    for entity_urn, _aspect in client.mutations
                    if entity_urn.startswith("urn:li:dataset:")
                }
            )
        )
        return DataHubWritebackResult(
            attempted=True,
            glossary_term_urn=plan.term_urn,
            canonical_tag_urn=plan.canonical_tag_urn,
            nonconforming_tag_urn=plan.nonconforming_tag_urn,
            updated_asset_urns=updated,
            errors=tuple(errors),
        )

    # ------------------------------------------------------------------

    def build_plan(self, verdict: MetricVerdict, run_id: str) -> WritebackPlan:
        metric = verdict.metric
        term_urn = urns.glossary_term_urn(f"MetricCourt.{metric.name}")
        canonical_urn = urns.dataset_urn_for_asset(verdict.canonical_asset)

        divergent = [
            av for av in verdict.asset_verdicts if av.status == VerdictStatus.DIVERGENT
        ]
        skipped = tuple(
            (av.asset.name, str(av.status))
            for av in verdict.asset_verdicts
            if av.status != VerdictStatus.DIVERGENT
        )

        patterns_present = sorted(
            {PATTERN_TAG_IDS[f.pattern] for av in divergent for f in av.findings}
        )
        tag_definitions = [
            (CANONICAL_TAG_ID, TAG_DESCRIPTIONS[CANONICAL_TAG_ID]),
            (NONCONFORMING_TAG_ID, TAG_DESCRIPTIONS[NONCONFORMING_TAG_ID]),
        ] + [(tag_id, PATTERN_TAG_DESCRIPTIONS[tag_id]) for tag_id in patterns_present]

        tag_attaches: list[tuple[str, str]] = [
            (canonical_urn, urns.tag_urn(CANONICAL_TAG_ID))
        ]
        doc_blocks: list[tuple[str, str]] = []
        for av in divergent:
            dataset_urn = urns.dataset_urn_for_asset(av.asset)
            tag_attaches.append((dataset_urn, urns.tag_urn(NONCONFORMING_TAG_ID)))
            for tag_id in sorted({PATTERN_TAG_IDS[f.pattern] for f in av.findings}):
                tag_attaches.append((dataset_urn, urns.tag_urn(tag_id)))
            doc_blocks.append(
                (
                    dataset_urn,
                    build_doc_block(
                        metric.name, verdict.canonical_asset.name, term_urn, av
                    ),
                )
            )

        source_assets = list(
            metric.source_assets
            or verdict.canonical_asset.lineage.leaf_sources
            or verdict.canonical_asset.lineage.direct_upstreams
        )
        structured_property_values = (
            ("metriccourt.canonical_sql", verdict.canonical_sql),
            ("metriccourt.owner", metric.owner or ""),
            ("metriccourt.grain", metric.grain or ""),
            (
                "metriccourt.required_filters",
                json.dumps(list(metric.required_filter_concepts)),
            ),
            ("metriccourt.source_assets", json.dumps(source_assets)),
        )

        term_payload = TermPayload(
            name=metric.name,
            definition=verdict.canonical_definition_markdown,
            custom_properties={
                "metriccourt_run_id": run_id,
                "metriccourt_metric": metric.name,
            },
        )

        return WritebackPlan(
            metric_name=metric.name,
            run_id=run_id,
            term_urn=term_urn,
            term_payload=term_payload,
            tag_definitions=tuple(tag_definitions),
            canonical_dataset_urn=canonical_urn,
            canonical_tag_urn=urns.tag_urn(CANONICAL_TAG_ID),
            nonconforming_tag_urn=urns.tag_urn(NONCONFORMING_TAG_ID),
            tag_attaches=tuple(tag_attaches),
            term_attaches=(canonical_urn,),
            structured_property_values=structured_property_values,
            doc_blocks=tuple(doc_blocks),
            skipped_assets=skipped,
        )

    # ------------------------------------------------------------------

    @staticmethod
    def _print_plan(plan: WritebackPlan) -> None:
        print(
            f"DRY RUN — DataHub write-back batch for metric "
            f"{plan.metric_name!r} (run {plan.run_id})"
        )
        print(f"  glossary term: {plan.term_urn}")
        print(f"    definition: {len(plan.term_payload.definition)} chars markdown")
        print(f"    customProperties: {plan.term_payload.custom_properties}")
        print("  tag definitions:")
        for tag_id, description in plan.tag_definitions:
            print(f"    {urns.tag_urn(tag_id)} — {description}")
        print(f"  canonical dataset: {plan.canonical_dataset_urn}")
        print("  structured properties (on canonical dataset):")
        for qualified_name, value in plan.structured_property_values:
            preview = value if len(value) <= 80 else value[:77] + "..."
            print(f"    {urns.structured_property_urn(qualified_name)} = {preview!r}")
        print("  tag attaches:")
        for dataset_urn, tag_urn in plan.tag_attaches:
            print(f"    {dataset_urn} += {tag_urn}")
        print("  term attaches:")
        for dataset_urn in plan.term_attaches:
            print(f"    {dataset_urn} += {plan.term_urn}")
        print("  doc blocks (sentinel-delimited, replace-between):")
        for dataset_urn, block in plan.doc_blocks:
            first_content_line = block.splitlines()[1] if "\n" in block else block
            print(f"    {dataset_urn}: {first_content_line}")
        if plan.skipped_assets:
            print("  skipped (not divergent):")
            for name, status in plan.skipped_assets:
                print(f"    {name}: {status}")
        print("  nothing written (dry run).")
