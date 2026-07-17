# WP-03 Write-Path Spike — Gate Memo (GATE INPUT A)

**Status: GREEN.** All required capabilities write and read back against the OSS
quickstart GMS (`http://localhost:8080`, server `v1.5.0.6`, CLI `acryl-datahub
1.3.1.7.post3`). Runner: `scripts/spike_writepath.py` (idempotent, exits 0 only
when every required line PASSes).

## Checklist result

| Capability | Result | Read-back evidence |
|---|---|---|
| Glossary term — create + markdown definition | **PASS** | `GlossaryTermInfoClass.definition` round-trips |
| Tag — create + attach, **MERGE** semantics | **PASS** | dataset `GlobalTags` = `{metric_nonconforming, metriccourt_preexisting}` — pre-seeded tag survived |
| Description — sentinel doc block, 2nd write no-op | **PASS** | `EditableDatasetPropertiesClass.description` identical after both writes; 2nd write skipped |
| Glossary term — attach to dataset | **PASS** | dataset `GlossaryTerms` = `{MetricCourt.spike}` |
| Structured property — on **dataset** (optional) | **PASS** (supported) | `StructuredProperties` values `['SELECT 1 AS spike']` |
| Structured property — on **glossary term** (optional) | **PASS** (supported) | `StructuredProperties` values `['SELECT 1 AS spike']` |

Structured properties were explicitly optional; both targets work on this
quickstart, so nothing is deferred for the write path.

## Which option won, and why

**Winner: hybrid — SDK v2 for read-modify-write on entities that have an SDK
entity class, classic emitter for entities that do not.** Neither surface is
sufficient alone in `acryl-datahub 1.3.1.7`.

- **SDK v2** (`from datahub.sdk import DataHubClient`) ships entity classes only
  for `dataset`, `tag`, `container`, `chart`, `dashboard`, `dataflow`, `datajob`,
  `mlmodel*`, `document`. There is **no** `glossaryTerm` or `structuredProperty`
  SDK entity (`datahub.sdk.glossary_term` / `datahub.sdk.structured_property` do
  not exist). Its value is the `Dataset` entity's read-modify-write helpers,
  which **merge automatically**: `.add_tag()` / `.add_term()` append to existing
  `GlobalTags` / `GlossaryTerms` rather than overwriting — verified by
  pre-seeding a tag and confirming it survived the SDK attach.
- **Classic emitter** (`DatahubRestEmitter.emit_mcp(MetadataChangeProposalWrapper(...))`)
  is required to *create* the glossary term, the structured-property definition,
  and to *assign* structured-property values, because those aspects have no SDK
  entity. `emit_mcp` on `StructuredProperties` is a full-aspect overwrite (fine
  for single-property spike; see caveat below).

## Where structured properties live

Both the **dataset** and the **glossary term** accept structured properties on
this quickstart. The definition (`StructuredPropertyDefinitionClass`) lists both
entity types and each assignment round-trips. Recommendation for MetricCourt:
put canonical-SQL / conformance metadata on the **dataset** (that is the object
lineage and search target), and keep the term as a taxonomy node. Term-level
structured props are available if we later want them.

## Exact class + method names to productionize (WP-13 writeback)

Reads / graph (`from datahub.ingestion.graph.client import DataHubGraph,
DatahubClientConfig`):
- `DataHubGraph(DatahubClientConfig(server=...)).get_aspect(urn, AspectClass)` —
  used for every read-back; returns the typed aspect or `None`.

SDK v2 (`from datahub.sdk import DataHubClient`):
- `client.entities.get(urn)` → `Dataset` entity
- `Dataset.add_tag(tag_urn)` / `Dataset.add_term(term_urn)` — **merge**
- `Dataset.set_description(text)` — writes `EditableDatasetProperties`
- `Dataset.set_structured_property(prop_urn, values)` (alt path; spike used the
  classic emit for symmetry with the definition write)
- `client.entities.update(entity)` — persists the modified entity
- `client.search.get_urns(...)`, `client.resolve.term(name=...)` — discovery

Classic emitter (`from datahub.emitter.rest_emitter import DatahubRestEmitter`,
`from datahub.emitter.mcp import MetadataChangeProposalWrapper`) with
`datahub.metadata.schema_classes`:
- Term create: `GlossaryTermInfoClass(name, definition, termSource)`
- Tag create: `TagPropertiesClass(name, description)`
- SP define: `StructuredPropertyDefinitionClass(qualifiedName, valueType,
  entityTypes=[...], cardinality, ...)`
- SP assign: `StructuredPropertiesClass(properties=[
  StructuredPropertyValueAssignmentClass(propertyUrn, values)])`
- URN builders: `datahub.metadata.urns.{DatasetUrn, GlossaryTermUrn, TagUrn,
  StructuredPropertyUrn}`

## Chosen approach for WP-13 writeback

1. **Attach/merge on datasets** (tags, terms, description) → SDK v2
   read-modify-write (`entities.get` → `add_tag`/`add_term`/`set_description` →
   `entities.update`). This gives merge-by-default and avoids clobbering
   ingested aspects.
2. **Create term / SP definition / assign SP** → classic `emit_mcp` (no SDK
   entity exists). Caveat: `StructuredProperties` emit is whole-aspect —
   if a dataset can carry multiple MetricCourt properties, read the existing
   `StructuredProperties` aspect first and merge the assignment list before
   emit, mirroring the tag/term merge.
3. **Every writeback verifies with `get_aspect` read-back** and only then reports
   success. Sentinel-delimited doc blocks (`<!-- metriccourt:start ... -->`)
   make the description write diffable and idempotent — re-write only when the
   read-back differs.

### `DataHubWritebackResult` (domain.py) — no change required
Current fields (`domain.py:216`): `attempted`, `glossary_term_urn`,
`canonical_tag_urn`, `nonconforming_tag_urn`, `updated_asset_urns`, `errors`.
Everything the spike writes maps onto these — term URN, the two tag URNs, the set
of mutated dataset URNs, and any failures into `errors`. Read-back failures
surface as `errors` entries, so the write-verify pattern needs no new field. **No
owner PR needed against the Jul 26 freeze.** (If we later want structured-property
provenance in the result, add an optional `structured_property_urns:
tuple[str, ...] = ()` — additive, non-breaking — but it is out of scope for the
required gate.)
