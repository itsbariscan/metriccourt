"""DataHub adapter — the ONLY module in MetricCourt that touches acryl-datahub.

Productionizes the WP-03 spike (``scripts/spike_writepath.py``) per the gate
memo ``docs/writepath_spike.md``, which is authoritative:

- dataset attaches (tag / term / editable description) use **SDK v2
  read-modify-write** (``entities.get`` -> ``add_tag``/``add_term``/
  ``set_description`` -> ``entities.update``) — merge-by-default, never
  clobbers ingested aspects;
- glossary-term creation, structured-property definitions, and
  structured-property value assignment use the **classic emitter**
  (``DatahubRestEmitter.emit_mcp(MetadataChangeProposalWrapper(...))``) —
  those aspects have no SDK v2 entity;
- ``StructuredProperties`` emit is whole-aspect, so existing assignments are
  read and merged before every emit;
- every write is verified with a ``DataHubGraph.get_aspect`` read-back and
  only then reported as a success.

All mutating methods are check-first (no write when the desired state is
already present) and return ``True`` only when an aspect actually changed;
actual mutations are also journaled in :attr:`DataHubClient.mutations` so the
write-back layer can prove "second identical run = zero aspect changes".

Clients are constructed lazily: instantiating :class:`DataHubClient` performs
no network I/O.
"""

from __future__ import annotations

import os
import warnings
from itertools import islice

from pydantic import BaseModel, ConfigDict

from metriccourt.datahub import urns

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # SDK v2 experimental banner fires on import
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
        StructuredPropertyDefinitionClass,
        StructuredPropertyValueAssignmentClass,
        TagPropertiesClass,
        UpstreamLineageClass,
    )
    from datahub.sdk import DataHubClient as _SdkDataHubClient

SENTINEL_END = "<!-- metriccourt:end -->"
_SENTINEL_START_PREFIX = "<!-- metriccourt:start"

_SEARCH_LIMIT = 100


class DataHubWriteError(RuntimeError):
    """A write did not verify on read-back."""


class DataHubAssetRef(BaseModel):
    """Lightweight reference to a DataHub asset returned by search."""

    model_config = ConfigDict(frozen=True)

    urn: str
    name: str


class TermPayload(BaseModel):
    """Desired state of a glossary term."""

    model_config = ConfigDict(frozen=True)

    name: str
    definition: str
    term_source: str = "INTERNAL"
    custom_properties: dict[str, str] = {}


def merge_sentinel_block(existing: str, block: str) -> str:
    """Merge a sentinel-delimited doc block into an existing description.

    Replace-between semantics: if the block's start marker line already exists
    in ``existing``, everything from it through the first ``metriccourt:end``
    marker is replaced by ``block``; otherwise ``block`` is appended after the
    existing text (which is preserved verbatim). Idempotent: merging the same
    block twice returns an identical string.
    """
    block = block.strip("\n")
    block_lines = block.splitlines()
    if not block_lines:
        raise ValueError("doc block is empty")
    start_marker = block_lines[0].strip()
    if not (start_marker.startswith(_SENTINEL_START_PREFIX) and start_marker.endswith("-->")):
        raise ValueError("doc block must begin with a metriccourt:start sentinel")
    if block_lines[-1].strip() != SENTINEL_END:
        raise ValueError("doc block must end with the metriccourt:end sentinel")

    lines = existing.splitlines()
    start_idx = next(
        (i for i, line in enumerate(lines) if line.strip() == start_marker), None
    )
    if start_idx is None:
        if not existing.strip():
            return block
        return existing.rstrip("\n") + "\n\n" + block

    end_idx = next(
        (i for i in range(start_idx, len(lines)) if lines[i].strip() == SENTINEL_END),
        len(lines) - 1,
    )
    return "\n".join(lines[:start_idx] + block_lines + lines[end_idx + 1 :])


class DataHubClient:
    """The adapter surface the rest of MetricCourt sees for DataHub."""

    def __init__(self, server: str | None = None, token: str | None = None) -> None:
        self._server = server or os.environ.get("DATAHUB_GMS_URL") or "http://localhost:8080"
        self._token = token or os.environ.get("DATAHUB_TOKEN") or None
        self._graph_instance: DataHubGraph | None = None
        self._sdk_instance: _SdkDataHubClient | None = None
        self._emitter_instance: DatahubRestEmitter | None = None
        self._mutations: list[tuple[str, str]] = []  # (entity_urn, aspect name)

    # -- lazy connections ---------------------------------------------------

    @property
    def _graph(self) -> DataHubGraph:
        if self._graph_instance is None:
            self._graph_instance = DataHubGraph(
                DatahubClientConfig(server=self._server, token=self._token)
            )
        return self._graph_instance

    @property
    def _sdk(self) -> _SdkDataHubClient:
        if self._sdk_instance is None:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self._sdk_instance = _SdkDataHubClient(
                    server=self._server, token=self._token
                )
        return self._sdk_instance

    @property
    def _emitter(self) -> DatahubRestEmitter:
        if self._emitter_instance is None:
            self._emitter_instance = DatahubRestEmitter(
                gms_server=self._server, token=self._token
            )
        return self._emitter_instance

    # -- mutation journal ---------------------------------------------------

    @property
    def mutations(self) -> tuple[tuple[str, str], ...]:
        """(entity_urn, aspect) pairs actually written since the last reset."""
        return tuple(self._mutations)

    def reset_mutations(self) -> None:
        self._mutations.clear()

    def _record(self, entity_urn: str, aspect: str) -> None:
        self._mutations.append((entity_urn, aspect))

    # -- reads --------------------------------------------------------------

    def search_assets(self, query: str, env: str | None = None) -> list[DataHubAssetRef]:
        """Full-text dataset search via SDK v2 ``client.search.get_urns``."""
        refs: list[DataHubAssetRef] = []
        for urn in islice(self._sdk.search.get_urns(query=query), _SEARCH_LIMIT):
            text = str(urn)
            if env is not None and f",{env})" not in text:
                continue
            if text.startswith("urn:li:dataset:"):
                name = text.rsplit(",", 2)[-2].split(".")[-1]
            else:
                name = text.rsplit(":", 1)[-1]
            refs.append(DataHubAssetRef(urn=text, name=name))
        return refs

    def get_upstream_urns(self, dataset_urn: str) -> tuple[str, ...]:
        aspect = self._graph.get_aspect(dataset_urn, UpstreamLineageClass)
        if aspect is None:
            return ()
        return tuple(up.dataset for up in aspect.upstreams)

    def get_dataset_description(self, dataset_urn: str) -> str | None:
        editable = self._graph.get_aspect(dataset_urn, EditableDatasetPropertiesClass)
        if editable is not None and editable.description is not None:
            return editable.description
        props = self._graph.get_aspect(dataset_urn, DatasetPropertiesClass)
        return props.description if props is not None else None

    # -- glossary term (classic emitter: no SDK v2 entity per gate memo) ----

    def upsert_glossary_term(self, term_id: str, info: TermPayload) -> str:
        term_urn = urns.glossary_term_urn(term_id)
        desired_props = dict(info.custom_properties)

        existing = self._graph.get_aspect(term_urn, GlossaryTermInfoClass)
        if (
            existing is not None
            and existing.name == info.name
            and existing.definition == info.definition
            and existing.termSource == info.term_source
            and dict(existing.customProperties or {}) == desired_props
        ):
            return term_urn

        self._emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=term_urn,
                aspect=GlossaryTermInfoClass(
                    name=info.name,
                    definition=info.definition,
                    termSource=info.term_source,
                    customProperties=desired_props,
                ),
            )
        )
        readback = self._graph.get_aspect(term_urn, GlossaryTermInfoClass)
        if readback is None or readback.definition != info.definition:
            raise DataHubWriteError(f"glossary term {term_urn} did not verify on read-back")
        self._record(term_urn, "glossaryTermInfo")
        return term_urn

    def attach_term(self, asset_urn: str, term_urn: str) -> bool:
        """Attach a glossary term to a dataset (SDK v2 read-modify-write, MERGE)."""
        aspect = self._graph.get_aspect(asset_urn, GlossaryTermsClass)
        present = {t.urn for t in aspect.terms} if aspect else set()
        if term_urn in present:
            return False

        entity = self._sdk.entities.get(asset_urn)
        entity.add_term(term_urn)
        self._sdk.entities.update(entity)

        readback = self._graph.get_aspect(asset_urn, GlossaryTermsClass)
        now_present = {t.urn for t in readback.terms} if readback else set()
        if term_urn not in now_present or not present <= now_present:
            raise DataHubWriteError(
                f"term attach {term_urn} -> {asset_urn} did not verify (merge) on read-back"
            )
        self._record(asset_urn, "glossaryTerms")
        return True

    # -- tags ---------------------------------------------------------------

    def ensure_tag(self, tag_id: str, description: str) -> str:
        tag_urn = urns.tag_urn(tag_id)
        existing = self._graph.get_aspect(tag_urn, TagPropertiesClass)
        if (
            existing is not None
            and existing.name == tag_id
            and (existing.description or "") == description
        ):
            return tag_urn

        self._emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=tag_urn,
                aspect=TagPropertiesClass(name=tag_id, description=description),
            )
        )
        readback = self._graph.get_aspect(tag_urn, TagPropertiesClass)
        if readback is None:
            raise DataHubWriteError(f"tag {tag_urn} did not verify on read-back")
        self._record(tag_urn, "tagProperties")
        return tag_urn

    def add_tag(self, asset_urn: str, tag_urn: str) -> bool:
        """Attach a tag to a dataset — MERGE with existing tags, never overwrite."""
        aspect = self._graph.get_aspect(asset_urn, GlobalTagsClass)
        present = {t.tag for t in aspect.tags} if aspect else set()
        if tag_urn in present:
            return False

        entity = self._sdk.entities.get(asset_urn)
        entity.add_tag(tag_urn)
        self._sdk.entities.update(entity)

        readback = self._graph.get_aspect(asset_urn, GlobalTagsClass)
        now_present = {t.tag for t in readback.tags} if readback else set()
        if tag_urn not in now_present or not present <= now_present:
            raise DataHubWriteError(
                f"tag attach {tag_urn} -> {asset_urn} did not verify (merge) on read-back"
            )
        self._record(asset_urn, "globalTags")
        return True

    # -- editable description (sentinel doc block) --------------------------

    def upsert_doc_block(self, asset_urn: str, markdown: str) -> bool:
        """Write a sentinel-delimited doc block into the editable description.

        ``markdown`` must be a full sentinel block
        (``<!-- metriccourt:start ... -->`` ... ``<!-- metriccourt:end -->``).
        Existing description text outside the sentinels is preserved; a
        pre-existing block for the same metric is replaced in place.
        """
        aspect = self._graph.get_aspect(asset_urn, EditableDatasetPropertiesClass)
        existing = aspect.description if aspect is not None and aspect.description else ""
        merged = merge_sentinel_block(existing, markdown)
        if merged == existing:
            return False

        entity = self._sdk.entities.get(asset_urn)
        entity.set_description(merged)
        self._sdk.entities.update(entity)

        readback = self._graph.get_aspect(asset_urn, EditableDatasetPropertiesClass)
        if readback is None or readback.description != merged:
            raise DataHubWriteError(
                f"doc block on {asset_urn} did not verify on read-back"
            )
        self._record(asset_urn, "editableDatasetProperties")
        return True

    # -- structured properties (classic emitter per gate memo) --------------

    def ensure_structured_property_definition(
        self,
        qualified_name: str,
        description: str,
        display_name: str | None = None,
        entity_types: tuple[str, ...] = ("dataset", "glossaryTerm"),
        value_type: str = "string",
        cardinality: str = "SINGLE",
    ) -> str:
        """Idempotently create a structured-property definition."""
        sp_urn = urns.structured_property_urn(qualified_name)
        existing = self._graph.get_aspect(sp_urn, StructuredPropertyDefinitionClass)
        if existing is not None and existing.qualifiedName == qualified_name:
            return sp_urn

        self._emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=sp_urn,
                aspect=StructuredPropertyDefinitionClass(
                    qualifiedName=qualified_name,
                    displayName=display_name or qualified_name,
                    valueType=f"urn:li:dataType:datahub.{value_type}",
                    entityTypes=[
                        f"urn:li:entityType:datahub.{entity_type}"
                        for entity_type in entity_types
                    ],
                    cardinality=cardinality,
                    description=description,
                ),
            )
        )
        readback = self._graph.get_aspect(sp_urn, StructuredPropertyDefinitionClass)
        if readback is None:
            raise DataHubWriteError(
                f"structured-property definition {sp_urn} did not verify on read-back"
            )
        self._record(sp_urn, "propertyDefinition")
        return sp_urn

    def set_structured_properties(self, entity_urn: str, props: dict[str, str]) -> bool:
        """Assign structured-property values, merging with existing assignments.

        ``StructuredProperties`` emit is whole-aspect (gate memo caveat), so the
        existing aspect is read first and foreign assignments are preserved.
        """
        desired = {
            urns.structured_property_urn(name): [value] for name, value in props.items()
        }
        aspect = self._graph.get_aspect(entity_urn, StructuredPropertiesClass)
        current = (
            {a.propertyUrn: list(a.values) for a in aspect.properties} if aspect else {}
        )
        merged = {**current, **desired}
        if merged == current:
            return False

        self._emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=entity_urn,
                aspect=StructuredPropertiesClass(
                    properties=[
                        StructuredPropertyValueAssignmentClass(
                            propertyUrn=prop_urn, values=values
                        )
                        for prop_urn, values in sorted(merged.items())
                    ]
                ),
            )
        )
        readback = self._graph.get_aspect(entity_urn, StructuredPropertiesClass)
        after = (
            {a.propertyUrn: list(a.values) for a in readback.properties}
            if readback
            else {}
        )
        missing = {
            prop_urn
            for prop_urn, values in desired.items()
            if after.get(prop_urn) != values
        }
        if missing:
            raise DataHubWriteError(
                f"structured properties {sorted(missing)} on {entity_urn} "
                "did not verify on read-back"
            )
        self._record(entity_urn, "structuredProperties")
        return True
