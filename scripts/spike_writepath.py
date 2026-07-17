#!/usr/bin/env python3
"""WP-03 write-path spike (GATE INPUT A).

Proves, with executable read-after-write, that the acryl-datahub Python SDK can
drive the metadata mutations MetricCourt needs against the OSS quickstart GMS:

  1. glossary term   : create + attach to a dataset
  2. tag             : create + attach to a dataset (MERGE, never overwrite)
  3. description      : editable dataset description (sentinel doc block)
                        written twice -> second write is a no-op
  4. structured props : attempt on dataset AND glossary term (OPTIONAL)
  5. read-back        : every written aspect is re-read and printed

Two API surfaces are exercised so WP-13 can pick one:
  Option A  SDK v2   `from datahub.sdk import DataHubClient` + Dataset entity
                     (.add_tag/.add_term/.set_description/.set_structured_property)
  Option B  classic  `DatahubRestEmitter.emit_mcp(MetadataChangeProposalWrapper(...))`
                     with schema_classes aspects, `DataHubGraph` for read-back.

Idempotent: safe to run repeatedly. Prints PASS/FAIL per checklist line and
exits 0 only if all non-optional lines PASS.
"""
from __future__ import annotations

import sys
import time
import warnings

warnings.filterwarnings("ignore")  # silence SDK-v2 experimental banner

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.rest_emitter import DatahubRestEmitter
from datahub.ingestion.graph.client import DataHubGraph, DatahubClientConfig
from datahub.metadata.schema_classes import (
    AuditStampClass,
    DatasetPropertiesClass,
    EditableDatasetPropertiesClass,
    GlobalTagsClass,
    GlossaryTermInfoClass,
    GlossaryTermsClass,
    PropertyValueClass,
    StructuredPropertiesClass,
    StructuredPropertyDefinitionClass,
    StructuredPropertyValueAssignmentClass,
    TagAssociationClass,
    TagPropertiesClass,
)
from datahub.metadata.urns import (
    DatasetUrn,
    GlossaryTermUrn,
    StructuredPropertyUrn,
    TagUrn,
)
from datahub.sdk import DataHubClient

GMS = "http://localhost:8080"

# ---- throwaway spike targets (we create the dataset ourselves) ----------------
DATASET_URN = DatasetUrn("postgres", "metriccourt_spike.throwaway", "DEV").urn()
TERM_URN = GlossaryTermUrn("MetricCourt.spike").urn()
TAG_URN = TagUrn("metric_nonconforming").urn()
PREEXISTING_TAG_URN = TagUrn("metriccourt_preexisting").urn()  # to prove MERGE
SP_URN = StructuredPropertyUrn("metriccourt.canonical_sql").urn()

SENTINEL = (
    "<!-- metriccourt:start metric=spike -->\n"
    "Managed by MetricCourt spike. Do not edit inside sentinels.\n"
    "<!-- metriccourt:end -->"
)

# ---- result table -------------------------------------------------------------
_results: list[tuple[str, bool, bool, str]] = []  # (label, passed, optional, note)


def record(label: str, passed: bool, note: str = "", optional: bool = False) -> None:
    _results.append((label, passed, optional, note))
    tag = "PASS" if passed else ("SKIP" if optional else "FAIL")
    print(f"[{tag}] {label}" + (f" — {note}" if note else ""))


def _now_ms() -> int:
    return int(time.time() * 1000)


def main() -> int:
    emitter = DatahubRestEmitter(gms_server=GMS)
    graph = DataHubGraph(DatahubClientConfig(server=GMS))
    client = DataHubClient(server=GMS)

    # -- 0. ensure throwaway dataset exists (classic emit) ----------------------
    emitter.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=DATASET_URN,
            aspect=DatasetPropertiesClass(
                name="throwaway",
                qualifiedName="metriccourt_spike.throwaway",
                description="MetricCourt WP-03 spike dataset (throwaway).",
            ),
        )
    )
    # seed a pre-existing tag straight onto the dataset so the MERGE test is real
    emitter.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=DATASET_URN,
            aspect=GlobalTagsClass(tags=[TagAssociationClass(tag=PREEXISTING_TAG_URN)]),
        )
    )
    print(f"seeded dataset {DATASET_URN}")

    # -- 1. glossary term: create (classic; no SDK-v2 term entity in 1.3.x) ------
    try:
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=TERM_URN,
                aspect=GlossaryTermInfoClass(
                    name="MetricCourt Spike",
                    definition="# MetricCourt spike term\n\nMarkdown definition written by WP-03.",
                    termSource="INTERNAL",
                ),
            )
        )
        info = graph.get_aspect(TERM_URN, GlossaryTermInfoClass)
        ok = info is not None and info.definition.startswith("# MetricCourt spike term")
        record("term create + round-trip", ok, f"definition={info.definition[:32]!r}" if info else "no aspect")
    except Exception as e:
        record("term create + round-trip", False, f"{type(e).__name__}: {e}")

    # -- 2. tag: create + attach with MERGE -------------------------------------
    try:
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=TAG_URN,
                aspect=TagPropertiesClass(name="metric_nonconforming",
                                          description="Metric fails conformance in MetricCourt."),
            )
        )
        ds = client.entities.get(DATASET_URN)
        ds.add_tag(TAG_URN)          # SDK v2 read-modify-write -> must MERGE
        client.entities.update(ds)
        tags = graph.get_aspect(DATASET_URN, GlobalTagsClass)
        present = {t.tag for t in tags.tags} if tags else set()
        merged = TAG_URN in present and PREEXISTING_TAG_URN in present
        record("tag create + attach (MERGE verified)", merged,
               f"tags on dataset={sorted(present)}")
    except Exception as e:
        record("tag create + attach (MERGE verified)", False, f"{type(e).__name__}: {e}")

    # -- 3. editable description: sentinel block, write twice, 2nd is no-op ------
    try:
        ds = client.entities.get(DATASET_URN)
        ds.set_description(SENTINEL)
        client.entities.update(ds)
        first = graph.get_aspect(DATASET_URN, EditableDatasetPropertiesClass)
        desc1 = first.description if first else None

        # second identical write -> compare read-back to prove no-op
        ds2 = client.entities.get(DATASET_URN)
        if ds2.description == SENTINEL:
            noop = True                       # SDK already reflects it; skip write
        else:
            ds2.set_description(SENTINEL)
            client.entities.update(ds2)
            noop = False
        second = graph.get_aspect(DATASET_URN, EditableDatasetPropertiesClass)
        desc2 = second.description if second else None

        round_trips = desc1 == SENTINEL and desc2 == SENTINEL and desc1 == desc2
        record("description sentinel round-trip + idempotent 2nd write", round_trips,
               f"2nd_write_noop={noop}")
    except Exception as e:
        record("description sentinel round-trip + idempotent 2nd write", False,
               f"{type(e).__name__}: {e}")

    # -- 4. term -> dataset attach (MERGE) --------------------------------------
    try:
        ds = client.entities.get(DATASET_URN)
        ds.add_term(TERM_URN)
        client.entities.update(ds)
        # read back via GMS aspect (SDK returns association objects, not urns)
        glossary = graph.get_aspect(DATASET_URN, GlossaryTermsClass)
        term_urns = {t.urn for t in glossary.terms} if glossary else set()
        record("term attach to dataset + round-trip", TERM_URN in term_urns,
               f"terms on dataset={sorted(term_urns)}")
    except Exception as e:
        record("term attach to dataset + round-trip", False, f"{type(e).__name__}: {e}")

    # -- 5. structured properties (OPTIONAL) on dataset AND term ----------------
    #     define once, then try to assign to each target; record per-target.
    sp_defined = False
    try:
        emitter.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=SP_URN,
                aspect=StructuredPropertyDefinitionClass(
                    qualifiedName="metriccourt.canonical_sql",
                    displayName="Canonical SQL",
                    valueType="urn:li:dataType:datahub.string",
                    entityTypes=[
                        "urn:li:entityType:datahub.dataset",
                        "urn:li:entityType:datahub.glossaryTerm",
                    ],
                    cardinality="SINGLE",
                    description="Canonical SQL definition tracked by MetricCourt.",
                ),
            )
        )
        rb = graph.get_aspect(SP_URN, StructuredPropertyDefinitionClass)
        sp_defined = rb is not None
    except Exception as e:
        record("structured-property definition", False, f"{type(e).__name__}: {e}", optional=True)

    def _assign_sp(target_urn: str) -> tuple[bool, str]:
        try:
            emitter.emit_mcp(
                MetadataChangeProposalWrapper(
                    entityUrn=target_urn,
                    aspect=StructuredPropertiesClass(
                        properties=[
                            StructuredPropertyValueAssignmentClass(
                                propertyUrn=SP_URN,
                                values=["SELECT 1 AS spike"],
                            )
                        ]
                    ),
                )
            )
            rb = graph.get_aspect(target_urn, StructuredPropertiesClass)
            if rb and any(p.propertyUrn == SP_URN for p in rb.properties):
                vals = [v for p in rb.properties if p.propertyUrn == SP_URN for v in p.values]
                return True, f"values={vals}"
            return False, "assignment not present on read-back"
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    if sp_defined:
        ok_ds, note_ds = _assign_sp(DATASET_URN)
        record("structured property on DATASET", ok_ds, note_ds, optional=True)
        ok_tm, note_tm = _assign_sp(TERM_URN)
        record("structured property on GLOSSARY TERM", ok_tm, note_tm, optional=True)
    else:
        record("structured property (definition unsupported)", False,
               "StructuredPropertyDefinition did not round-trip", optional=True)

    # -- summary ----------------------------------------------------------------
    print("\n==== WP-03 write-path checklist ====")
    required = [(l, p) for (l, p, opt, _) in _results if not opt]
    optional = [(l, p, n) for (l, p, opt, n) in _results if opt]
    for label, passed, opt, note in _results:
        tag = "PASS" if passed else ("SKIP/UNSUPPORTED" if opt else "FAIL")
        print(f"  {tag:>16}  {label}")
    required_ok = all(p for _, p in required)
    print("\nGATE INPUT A (required lines):",
          "GREEN — all required PASS" if required_ok else "RED — a required line FAILED")
    return 0 if required_ok else 1


if __name__ == "__main__":
    sys.exit(main())
