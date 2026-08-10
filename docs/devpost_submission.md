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
Every data team has the same fight: three dashboards, three "revenue" numbers, and nobody can say
which is correct without a half-day archaeology dig through SQL. The definitions diverge for boring,
mechanical reasons — a different filter, a different join grain, a different time window — but that
cause is invisible in the catalog. DataHub knows the assets *exist*; it doesn't know *which
definition is canonical* or *why the others disagree*.

### What it does
MetricCourt is a metric-reconciliation agent for a dbt + DataHub stack. It:

1. **Finds** every asset computing the same business metric (`revenue`, `active_users`).
2. **Proves — mechanically — why** they diverge, with a deterministic SQLGlot diff engine that
   classifies divergence into five named patterns: P1 filter, P2 join grain, P3 time window /
   timezone, P4 aggregation argument / distinctness, P5 source table. Rules decide; the LLM only
   narrates, and `--no-llm` turns narration off entirely without changing a single verdict.
3. **Writes one canonical definition back to DataHub** — a glossary term with a markdown definition,
   `metric_canonical` / `metric_nonconforming` tags, a sentinel-delimited documentation block, and a
   `canonical_sql` structured property. Every write is verified by typed read-back.
4. **Closes the loop:** DataHub's open-source **Analytics Agent** then answers the revenue question
   *from the metadata MetricCourt wrote*, and its own context-quality score moves.

The verdict ships as a self-contained "courtroom" HTML report: the **charge** (which assets claim the
metric), the **evidence** (the mechanical diff, fragment by fragment), the **verdict**
(CONFORMING / DIVERGENT / UNKNOWN), and the **sentence** (what got written back to DataHub).
UNKNOWN is a first-class outcome — an honest "the AST can't decide this," never a guess.

### How we built it — verified milestones
- ✅ **Write path proven end-to-end** against the OSS DataHub quickstart. Glossary-term create +
  definition, tag create + **merge-safe** attach (a pre-seeded tag survives our write), idempotent
  sentinel description blocks, term attach, and structured properties on both dataset and glossary
  term — all round-trip on read-back (`docs/writepath_spike.md`). The strategy is a deliberate
  hybrid: DataHub **SDK v2** read-modify-write where merge semantics matter, classic
  `emit_mcp` for entities the SDK has no class for.
- ✅ **Agent loop closed and measured, 8 runs across two DataHub versions**
  (`docs/agent_loop.md`, `docs/agent_loop_aug10.md`). Protocol per run: reset the catalog to messy,
  ask in a fresh conversation (**before**), run MetricCourt with `--write-back`, ask the same
  question in another fresh conversation (**after**). Result: **8 of 8 after-runs select the
  canonical `fct_revenue` and cite the glossary definition in the answer text** — 5/5 on quickstart
  `v1.5.0.6`, 3/3 on `v1.7.0` — and reject the decoys by their `metric_nonconforming` tag.
  The agent's own context-quality score rises with the write-back (after-runs measured 4–5), but we
  deliberately do **not** headline it: measured across identical resets the before-score ranged
  2–5, so the honest signal is the agent's written reason and its citation, not a bare number.
- ✅ **Deterministic diff engine** over 12 dbt mart models (2 metrics × 5 planted patterns + 2
  canonicals) on a live Postgres 16 warehouse with hand-verified seed numbers. **168 unit tests**
  green, layer boundaries enforced by import-linter, full `scripts/e2e_demo.sh` runs cold from an
  empty Docker to an open verdict report.
- ✅ **Pointed at real repositories.** 6 public dbt codebases scanned static-AST-only: GitLab's
  data team (2709 models → 236 metric candidates → 20 clusters → 11 auto-triaged → **2 confirmed**
  after hand-reading), plus Tuva Health, Velir/dbt-ga4, snowplow-unified, Fivetran dbt_stripe and
  dbt_netsuite (**13 further confirmed divergences**). Full write-ups in `realworld/findings/`.

### Challenges we ran into
- **No single DataHub write surface is sufficient.** SDK v2 ships entity classes for datasets and
  tags but not for glossary terms or structured properties; the classic emitter can create those but
  overwrites whole aspects. The hybrid gets merge semantics where it matters and falls back where
  it must.
- **The Analytics Agent silently loads zero catalog tools when the GMS token is empty** — the
  quickstart's no-auth default. Fix: a non-empty dummy token, ignored server-side. Without it the
  agent answers fluently and grounds in nothing.
- **Our own measurement nearly lied to us.** A *dead* conversation still returns a plausible
  `{"score": 3, "reason": "No context lookups yet"}`, and a whole-transcript "did it mention the
  term?" check always passes because tool-call JSON embeds the term URN. Both traps produce a clean
  green run that proves nothing. We rewrote the harness to score only the final answer text and to
  fail loudly on `ERROR` events — and then reported the noisy result honestly (see below).

### What we learned
Determinism is what made this demo defensible: because the AST rules decide and the LLM only
narrates, every verdict on screen can be re-derived by anyone who clones the repo. The measurement
was harder than the build — our first "green" agent-loop numbers came from conversations that had
died, and the honest fix cost a day. And an LLM's self-reported quality score is a noisy instrument:
re-running the identical loop after a DataHub version bump moved the numbers (before 2–5, after 4–5)
while the behaviour we actually care about — selecting the canonical asset and citing the written
definition — held on every single run. We report the behaviour, not the number.

### What's next
- Close the auto-detection gap the real-repo scans exposed: on GitLab the clusterer surfaced the
  divergences for triage, but across the five round-2 repos it auto-surfaced **0 of 13** findings
  that hand-reading confirmed. Clustering by name-token + shared lineage is too weak for real
  warehouses; column-level lineage and semantic grain inference are the next lever.
- Adopt DataHub's own `showcase-ecommerce` datapack as a second corpus — its four Tableau
  custom-SQL revenue sheets are a genuine P1+P2+P4 divergence set with a published answer key.
- Upstream contribution: a `metric-reconcile` skill for `datahub-skills` (no metric-reconciliation
  skill exists there today) and an RFC for a first-class MetricDefinition aspect.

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
