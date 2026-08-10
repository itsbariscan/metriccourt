# MetricCourt — FINAL Devpost submission copy (Aug 10, 2026)

Paste each block into the matching field on the Devpost form. Every number here is traceable to a
committed artifact in this repo — `docs/writepath_spike.md`, `docs/agent_smoke.md`,
`docs/agent_loop.md`, `realworld/findings/`. Two fields stay owner-action because they are physical
assets, not text: **Field 8 (video URL)** and **Field 9 (gallery images)**.

---

## Field 1 — Project name
```
MetricCourt
```

## Field 2 — Tagline
```
Which revenue number is right? MetricCourt puts every conflicting metric definition on trial, writes one canonical truth back to DataHub, and lets DataHub's own Analytics Agent answer from it.
```

## Field 3 — Category
```
Agents That Do Real Work
```

## Field 4 — Description (main body)

### The problem

Every data team has the same fight. Three dashboards, three "revenue" numbers, and nobody can say which one is correct without spending half a day reading SQL.

The definitions diverge for boring, mechanical reasons: a different filter, a different join grain, a different time window. But that cause is invisible in the catalog. DataHub knows the assets exist. It doesn't know which definition is canonical, or why the others disagree.

### What it does

MetricCourt reconciles metric definitions in a dbt + DataHub stack.

It finds every asset computing the same business metric. It parses each one's compiled SQL with SQLGlot and diffs it against the canonical definition across five deterministic patterns: filter, join grain, time window, aggregation, and source table. Rules decide the verdict. The language model only writes the prose, and `--no-llm` turns it off without changing a single result.

Verdicts are CONFORMING, DIVERGENT, or UNKNOWN. UNKNOWN is a real outcome, not a fallback. It means the AST couldn't decide, and we'd rather say that than guess.

Then it writes one canonical definition back into DataHub: a glossary term with a markdown definition, `metric_canonical` and `metric_nonconforming` tags, a documentation block, and a `canonical_sql` structured property. Every write is verified by reading it back.

Finally, DataHub's own Analytics Agent answers the revenue question from that definition instead of guessing from a tag.

The output is a self-contained HTML report: which assets claim the metric, the mechanical evidence fragment by fragment, the verdict, and a receipt of what got written back.

### How we built it

The write path is proven end to end against the OSS quickstart. Glossary term creation, merge-safe tag attachment (a pre-seeded tag survives our write), idempotent documentation blocks, and structured properties on both dataset and glossary term all round-trip on read-back. The strategy is a hybrid because it had to be: SDK v2 where merge semantics matter, the classic emitter for entities the SDK has no class for.

The agent loop is closed and measured across 8 runs on two DataHub versions. Each run resets the catalog, asks in a fresh conversation, runs MetricCourt with write-back, then asks again in another fresh conversation. All 8 after-runs selected the canonical `fct_revenue` and cited the glossary definition in their answer text. We don't headline the quality score, because measured across identical resets it ranged from 2 to 5. The behaviour is stable. The number isn't.

The diff engine runs over 12 dbt mart models on a live Postgres warehouse with hand-verified seed numbers. 168 unit tests, 24 live integration tests, layer boundaries enforced by import-linter, and a one-shot script that goes from empty Docker to an open report.

We also pointed it at 6 public dbt repositories. GitLab's data team: 2709 models, 236 metric candidates, 20 clusters, 11 auto-triaged, 2 confirmed after hand-reading. Plus 13 more confirmed divergences across Tuva Health, dbt-ga4, snowplow-unified, dbt_stripe and dbt_netsuite.

### Challenges we ran into

No single DataHub write surface was enough. SDK v2 ships entity classes for datasets and tags but not for glossary terms or structured properties. The classic emitter can create those, but it overwrites whole aspects.

The Analytics Agent silently loads zero catalog tools when the GMS token is empty, which is the quickstart's no-auth default. It answers fluently and grounds in nothing. That cost us hours.

Our own measurement nearly lied to us. A dead conversation still returns a plausible score of 3 with the reason "No context lookups yet". And a whole-transcript check for "did it mention the term?" always passes, because the tool-call JSON contains the term URN. Both produce a clean green run that proves nothing. We rewrote the harness to score only the final answer text.

### What we learned

Determinism is what made this defensible. Because the rules decide and the model only narrates, every verdict on screen can be re-derived by anyone who clones the repo.

The measurement was harder than the build. Our first green numbers came from conversations that had already died. And when we re-ran the identical loop after a DataHub version bump, the scores moved while the behaviour we actually care about held on every run. So we report the behaviour.

### What's next

Close the detection gap the real-repo scans exposed. On GitLab our clusterer surfaced the divergences for triage, but across the five round-2 repos it auto-surfaced 0 of the 13 findings that hand-reading confirmed. Clustering by name token and shared lineage is too weak for real warehouses. Column-level lineage and semantic grain inference are the next lever.

Adopt DataHub's `showcase-ecommerce` datapack as a second corpus. Its four Tableau custom-SQL revenue sheets are a genuine divergence set with a published answer key.

Upstream: a `metric-reconcile` skill for `datahub-skills`, and an RFC for a first-class MetricDefinition aspect.

## Field 5 — How did you use DataHub?

MetricCourt uses DataHub as both its **write target** and its **agent runtime**.

**Metadata write surfaces** (verified by read-back, `docs/writepath_spike.md`):
- **SDK v2** (`from datahub.sdk import DataHubClient`) — read-modify-write on `Dataset`:
  `add_tag` / `add_term` (merge-by-default), `set_description` (`EditableDatasetProperties`).
- **Classic emitter** (`DatahubRestEmitter.emit_mcp` + `MetadataChangeProposalWrapper`) — glossary
  term create (`GlossaryTermInfoClass`), tag create (`TagPropertiesClass`), structured-property
  definition and assignment (`StructuredPropertyDefinitionClass` / `StructuredPropertiesClass`).
- **Graph reads** (`DataHubGraph.get_aspect`) — every write verified by typed read-back; a second
  identical run changes zero aspects.
- **Lineage / siblings** — the dbt and Postgres ingestion recipes share
  `platform_instance: metriccourt`, so each dbt model and its warehouse table form a sibling pair;
  `scripts/assert_datahub.sh assert_sibling_pair fct_revenue` asserts it. Order matters: ingest dbt
  first, then Postgres, or the association hook never fires.

**Analytics Agent context surfaces** (`docs/agent_smoke.md`, `docs/agent_loop.md`):
the open-source `datahub-analytics-agent` pointed at our local GMS, using its read context tools
(`search`, `get_entities`, `get_lineage`, `search_documents`, `list_schema_fields`, 10 total). Its
write-back tools stay disabled: **MetricCourt is the sole writer** during the demo, so any metadata
the agent grounds on is provably ours.

## Field 6 — Built With
```
python, datahub, acryl-datahub, dbt, postgresql, sqlglot, pydantic, typer, jinja2,
langchain, datahub-analytics-agent, claude-sonnet-5, openrouter, docker, apache-2.0
```
The loop-closing agent is DataHub's own open-source `datahub-analytics-agent`, which we configure
and drive — running `anthropic/claude-sonnet-5` through an OpenAI-compatible OpenRouter endpoint
against our local GMS. MetricCourt's own engine is deterministic: its optional narration layer is
pluggable (any OpenAI-compatible model) and is switched off with `--no-llm` for the demo, so every
verdict on screen comes from SQLGlot AST rules alone.

## Field 7 — Links
- **Code repository:** https://github.com/itsbariscan/metriccourt (public, Apache-2.0)
- **License:** Apache License 2.0 (`LICENSE` in repo)
- **Live demo URL:** none — MetricCourt is a local CLI tool; reproduce with the README quickstart.

## Field 8 — Video demo URL  ⬜ OWNER ACTION
```
<paste the YouTube/Vimeo URL here — unlisted or public, ≤3 min>
```
A file committed to the repo does not qualify. Confirm the URL resolves in an incognito window
before submitting. Shot list: `docs/video_script.md`.

## Field 9 — Gallery images  ⬜ OWNER ACTION
Devpost uses the first image as the thumbnail. Order:
1. Courtroom HTML report — charge / evidence / verdict / sentence.
2. DataHub UI — glossary term + `canonical_sql` structured property + tags on `fct_revenue`.
3. Analytics Agent answering the revenue question, context-quality score visible.

## Field 10 — How to run
```
Prereqs: Docker Desktop (>= 10 GiB RAM), Python 3.11+ (3.12 recommended).

git clone https://github.com/itsbariscan/metriccourt && cd metriccourt
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev,datahub]" \
    pydantic-settings dbt-core dbt-postgres psycopg2-binary 'acryl-datahub[dbt,postgres]'
scripts/setup_datahub.sh    # DataHub OSS quickstart (GMS :8080, frontend :9002)
scripts/demo_up.sh          # Postgres 16 warehouse + dbt seed/build + ingestion
make e2e                    # reconcile -> write-back -> report (opens in the browser)

Engine only, no services needed:
metriccourt run --metric revenue --config configs/metriccourt.demo.yml \
    --manifest tests/fixtures/manifests/demo_manifest.json --no-llm --out out/demo
```

## Field 11 — Team
```
Baris Can Sayin — solo (Devpost representative). Design, implementation, evaluation.
```

## Field 12 — Prize opt-ins
- Apache-2.0, public repo — opt into every open-source / OSS-contribution track offered.
- Primary track: **Agents That Do Real Work**.

---

## Field 13 — Hackathon-specific form fields

**Challenge category:** Agents That Do Real Work

**Public code repository:** `https://github.com/itsbariscan/metriccourt`
(Apache-2.0 detected by GitHub and shown in the About panel — verified.)

**URL for judges to test functionality:** `https://github.com/itsbariscan/metriccourt#quickstart-5-commands`
MetricCourt is a local CLI; there is no hosted demo. The quickstart is the honest entry point.

**Artifacts link:** `https://github.com/itsbariscan/metriccourt/tree/main/examples/revenue_verdict`
Contains a generated verdict report (`index.html`) and the machine-readable `run_result.json`, so
judges can evaluate output quality without running anything.

**DataHub technologies used:** DataHub Core / OSS quickstart · Python SDK (SDK v2 + classic
emitter) · Metadata ingestion (dbt + Postgres recipes) · GraphQL / REST APIs · Analytics Agent ·
Glossary Terms · Tags · Structured Properties · Documentation.

**Country of residence:** Türkiye

**Newly created during the Submission Period (July 6 – Aug 10, 2026):** Yes — first commit
2026-07-17.

**Did you contribute to DataHub during the hackathon?**
```
No merged PRs — we ran out of time. Two things we identified and intend to file:
(1) `datahub datapack --help` crashes because setup.py's package_data omits
datahub.cli.datapack.resources, so DATAPACK_AGENT_CONTEXT.md is missing from the wheel
(list/info/load --help work);
(2) datahub-skills has no metric-reconciliation skill — we drafted a `metric-reconcile`
skill proposal modelled on datahub-enrich.
```

**Pre-existing code disclosure**
```
None of our own. Standard open-source dependencies only: SQLGlot, pydantic, typer, Jinja2,
acryl-datahub SDK, dbt-core/dbt-postgres. The loop-closing agent is DataHub's own
open-source datahub-analytics-agent package, configured but not modified. AI coding
assistants were used throughout, as permitted.
```

---

## Field 14 — Feedback Prize answers

**Would you like to be considered for the $50 Feedback Prize?** Yes

**Which parts of DataHub felt polished or useful?**
```
- `datahub docker quickstart` brought a full stack up from cold on Apple Silicon with one
  command, and re-running it was genuinely idempotent.
- SDK v2 (`from datahub.sdk import DataHubClient`) merge-by-default on datasets: add_tag /
  add_term preserved pre-existing tags without us writing read-modify-write code.
- Structured properties are the right primitive for machine-readable metric metadata —
  definition + assignment + typed read-back all worked first try.
- The dbt<->warehouse sibling association is excellent once ingested in the right order.
- The Analytics Agent's DataHub context tools grounded on exactly the metadata we wrote,
  including structured property values, with no prompt engineering on our side.
```

**Where did you get stuck or lose time?**
```
1. The Analytics Agent silently loads ZERO DataHub context tools when DATAHUB_GMS_TOKEN is
   empty — which is the no-auth quickstart's default. It answers fluently, grounded in
   nothing, with no warning. Cost us hours. Fix was a non-empty dummy token, ignored
   server-side. This deserves a startup warning.
2. SDK v2 has no entity class for glossary terms or structured property definitions, so we
   had to hybridise: SDK v2 for dataset tag/term/description, classic emit_mcp for the rest.
   emit_mcp is whole-aspect, so a dataset carrying more than one structured property needs a
   manual read-merge-write. Not documented anywhere we could find.
3. dbt<->Postgres sibling association only fires if you ingest dbt FIRST, then the warehouse.
   The reverse order silently produces no siblings. We lost a while before finding this.
4. Quickstart fails if signingKey is empty; generated keys live in ~/.datahub/quickstart/.env.
5. The agent's context-quality endpoint returns a plausible {"score": 3, "reason": "No context
   lookups yet"} for a conversation that DIED. A harness reading only the score records a
   clean-looking result for a run that never happened. This is the most dangerous behaviour
   we found — it silently produces false green measurements.
6. The agent's DATABASE_URL must be sqlite+aiosqlite://, not sqlite:// — the error when you
   get it wrong doesn't say so.
```

**If you had unlimited engineering time on DataHub, what would you build or fix first?**
```
A first-class metric-definition aspect: canonical SQL, grain, and required-filter concepts,
attached to a glossary term and queryable through the graph. Today everyone reinvents this on
structured properties with no shared schema, so no two teams' metric metadata is interoperable
and agents can't rely on it. Second: column-level lineage exposed for reasoning, so tools can
cluster "assets computing the same metric" without falling back to name matching — the weakest
part of our own pipeline.
```

**Any bugs, errors, or unexpected behaviour?**
```
- `datahub datapack --help` -> crashes with a missing-resource error; DATAPACK_AGENT_CONTEXT.md
  is not shipped in the wheel (setup.py package_data omits datahub.cli.datapack.resources).
  `datahub datapack list/info/load --help` work fine, so it's the group help that's broken.
- Empty GMS token -> agent builds zero context tools, no warning (see above).
- Quality endpoint on a dead conversation returns score 3 with reason "No context lookups yet"
  instead of an error state.
```

---

## Pre-submit checklist
| Item | State |
|---|---|
| Repo public + Apache-2.0 | ⬜ **flip to public before submit** |
| Video URL hosted + incognito-verified | ⬜ owner action |
| Gallery images (≥1, first = thumbnail) | ⬜ owner action |
| README version table matches shipped stack | ✅ |
| All text fields above | ✅ paste-ready |
