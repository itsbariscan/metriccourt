# MetricCourt — Devpost Submission Draft (WP-20a)

> **SUPERSEDED — do not paste from this file.** The final, placeholder-free submission copy is
> `docs/devpost_submission.md`. This draft is kept for its planning notes only; its stack version
> numbers (`acryl-datahub 1.3.1.7.post3`, GMS `v1.5.0.6`) are stale — the shipped stack is
> `acryl-datahub 1.6.0.15` against quickstart `v1.7.0`.

Draft of every Devpost submission-form field for **Build with DataHub: The Agent Hackathon**.
Copy each block into the matching field on the live form. Every factual claim below is grounded in
what is **committed in this repo** — `docs/writepath_spike.md` (write-path gate, GREEN) and
`docs/agent_smoke.md` (Analytics Agent gate, GREEN, context-quality 5/5). Anything not yet proven is
marked `[PLACEHOLDER: ...]` with an owner/action so nothing is discovered on deadline day.

> **Draft-status legend:** ✅ grounded in a committed gate memo · 🟡 built but not yet demo-verified
> end-to-end · ⬜ `[PLACEHOLDER]` — must be filled before submit.

---

## Field 1 — Project name
```
MetricCourt
```

## Field 2 — Tagline / elevator pitch (one line)
```
Which revenue number is right? MetricCourt puts every conflicting metric definition on trial, writes one canonical truth back to DataHub, and lets DataHub's own Analytics Agent answer from it.
```

## Field 3 — Submission category / prize track
```
Agents That Do Real Work
```
Why it fits: MetricCourt is not a chatbot wrapper — it performs a concrete, verifiable unit of data
governance work (detect divergence → prove the mechanical cause → write canonical metadata back to
the catalog → verify the read-back), and it closes the loop by measurably improving what the DataHub
Analytics Agent can answer afterward.

## Field 4 — Description (main rich-text body)

Paste the following as the project story. Section headers match Devpost's usual prompts.

### The problem / inspiration
Every data team has the same fight: three dashboards, three "revenue" numbers, and nobody can say
which is correct without a half-day archaeology dig through SQL. The definitions diverge for boring,
mechanical reasons — a different filter, a different join grain, a different time window — but that
cause is invisible in the catalog. DataHub knows the assets *exist*; it doesn't know *which
definition is canonical* or *why the others disagree*.

### What it does
MetricCourt is a metric-reconciliation agent for a dbt + DataHub stack. It:
1. **Finds** every asset computing the same business metric (e.g. `revenue`, `active_users`).
2. **Proves — mechanically — why** their definitions diverge, using a deterministic SQLGlot-based
   diff engine that classifies divergence into named patterns (filters, join grain, time window,
   aggregation, source table) rather than hand-waving with an LLM.
3. **Writes one canonical definition back to DataHub** — a glossary term with a markdown definition,
   canonical/non-conforming tags, a sentinel-delimited documentation block, and a `canonical_sql`
   structured property — every write verified by read-back.
4. **Closes the loop:** DataHub's open-source **Analytics Agent** then answers the revenue question
   *from the canonical metadata MetricCourt wrote*, with a measurably higher context-quality score.

The output is a self-contained "courtroom" HTML report: the charge (which metrics disagree), the
evidence (the mechanical diff), the verdict (the canonical definition), and the sentence (what got
written back).

### How we built it — verified milestones
- ✅ **Write-path proven end-to-end** against the OSS DataHub quickstart GMS (`v1.5.0.6`, CLI
  `acryl-datahub 1.3.1.7.post3`). Glossary-term create + definition, tag create + **merge-safe**
  attach (a pre-seeded tag survives the write), idempotent sentinel description blocks, term
  attach, and structured properties on both dataset and glossary term — **all round-trip on
  read-back** (`docs/writepath_spike.md`, gate GREEN). The write strategy is a deliberate hybrid:
  DataHub **SDK v2** read-modify-write for merge-by-default on datasets, classic
  `emit_mcp` for entities the SDK has no class for (glossary term, structured-property definition).
- ✅ **Analytics Agent loop proven** on the same local OSS quickstart. The agent (open-source
  `datahub-analytics-agent`) connects to our local GMS, calls DataHub's `search` and `get_entities`
  context tools, and grounds its answer in the actual catalog — returning the exact dataset URN,
  platform, and the `canonical_sql` structured property MetricCourt's write-path produced. The
  agent's own **context-quality score was 5/5 ("Excellent")** for the grounded answer, and its
  always-on `/improve-context` skill correctly identified real documentation gaps to write back
  (`docs/agent_smoke.md`, gate GREEN).
- 🟡 Deterministic diff engine over 12 dbt mart models (2 metrics × 5 planted divergence patterns +
  2 canonicals), with hand-verified seed numbers. *[Built; end-to-end demo verification pending.]*

### Challenges we ran into (real, from the gate memos)
- **No single DataHub write surface is sufficient in `acryl-datahub 1.3.1.7`.** SDK v2 ships entity
  classes for datasets/tags/etc. but **not** for glossary terms or structured properties; the classic
  emitter can create those but overwrites whole aspects. We settled on a hybrid that gets merge
  semantics where it matters and falls back to `emit_mcp` where it must.
- **The Analytics Agent silently loads zero catalog tools when the GMS token is empty** — which is
  the quickstart's no-auth default. Fix: pass a non-empty dummy token (ignored server-side by a
  no-auth GMS). Documented so the demo doesn't mysteriously fail to ground.

### Accomplishments we're proud of
Both hard technical bets — writing canonical metadata into DataHub *and* getting DataHub's own agent
to answer from it — are proven against a real OSS quickstart with committed, reproducible gate memos,
not slideware.

### What we learned
`[PLACEHOLDER: 2–3 sentence honest reflection — fill after the full before/after demo is recorded.]`

### What's next
- 🟡 Run the full **before/after** beat end-to-end: agent answers the revenue question against the
  messy catalog (low score) → MetricCourt writes back → agent re-answers from canonical metadata
  (higher score), captured on video.
- ⬜ `[PLACEHOLDER: real-repo static-scan coda — findings from scanning a public dbt repo (GitLab
  priority); needs WP-17 output: parsed_files count, UNKNOWN-rate, any un-planted divergence found.]`

## Field 5 — "How did you use DataHub?" (hackathon-specific prompt)

MetricCourt uses DataHub as both its **write target** and its **agent runtime**:

**DataHub SDK / metadata write surfaces (verified in `docs/writepath_spike.md`):**
- **SDK v2** (`from datahub.sdk import DataHubClient`) — read-modify-write on the `Dataset` entity:
  `add_tag` / `add_term` (merge-by-default), `set_description` (writes `EditableDatasetProperties`).
- **Classic emitter** (`DatahubRestEmitter.emit_mcp` + `MetadataChangeProposalWrapper`) — glossary
  term create (`GlossaryTermInfoClass`), tag create (`TagPropertiesClass`), structured-property
  definition and assignment (`StructuredPropertyDefinitionClass` / `StructuredPropertiesClass`).
- **Graph reads** (`DataHubGraph.get_aspect`) — every write is verified by typed read-back.
- **Lineage / siblings** — dbt + Postgres ingestion recipes set `platform_instance: metriccourt` so
  the dbt model and its warehouse table form a sibling pair; MetricCourt groups "same metric" assets
  across this lineage. `[PLACEHOLDER: confirm sibling-pair assertion evidence reference once WP-05
  re-runs scripts/assert_datahub.sh.]`

**DataHub Analytics Agent context surfaces (verified in `docs/agent_smoke.md`):**
- The open-source `datahub-analytics-agent` pointed at our local GMS, using its DataHub context tools
  — read tools `search`, `get_entities`, `get_lineage`, `search_documents`, `list_schema_fields` (10
  total) and write-back tools `add_structured_properties`, `update_description`, `add_tags`,
  `add_glossary_terms`, `save_document` (gated off by default). The agent grounded on the exact
  metadata MetricCourt writes and self-scored context quality **5/5**.

## Field 6 — Built With (tags)
```
python, datahub, acryl-datahub, dbt, postgresql, sqlglot, pydantic, typer, jinja2,
langchain, datahub-analytics-agent, claude, openrouter, docker, apache-2.0
```
Notes: core CLI is Python 3.11+ (`sqlglot` for the deterministic diff, `pydantic` domain types,
`typer` CLI, `jinja2` for the HTML report). DataHub OSS quickstart (`acryl-datahub 1.3.1.7.post3`,
GMS `v1.5.0.6`) is the catalog; Postgres 16 is the demo warehouse; the Analytics Agent runs on
`langchain` with an OpenAI-compatible LLM (`anthropic/claude-sonnet-5` via OpenRouter).

## Field 7 — Try it out / links
- **Code repository:** `https://github.com/itsbariscan/metriccourt`
- **License:** Apache License 2.0 (see `LICENSE` in repo) ✅
- **Live demo URL:** none — MetricCourt is a local/CLI tool; reproduce via the repo README + demo
  scripts (`scripts/setup_datahub.sh`, `scripts/demo_up.sh`).

## Field 8 — Video demo URL (REQUIRED, publicly hosted)
```
[PLACEHOLDER: publicly hosted video URL — YouTube or Vimeo, unlisted-or-public, ≤3 min.
 A file committed to the repo does NOT qualify. Owner: <name>. Rough cut due Aug 6, final Aug 8–9.]
```
⚠️ This is the single highest-risk required field. It cannot be a repo file. Confirm the hosted URL
resolves in an incognito window before submit.

## Field 9 — Image gallery / screenshots + thumbnail
Devpost requires at least one image and uses the first as the thumbnail. Planned shots:
1. ⬜ `[PLACEHOLDER: the "courtroom" HTML report — charge/evidence/verdict/sentence.]`
2. ⬜ `[PLACEHOLDER: DataHub UI showing MetricCourt's write-back — glossary term + canonical_sql
   structured property + tags on the dataset (before/after side by side).]`
3. ⬜ `[PLACEHOLDER: Analytics Agent answering the revenue question with the context-quality score
   visible.]`
4. ⬜ `[PLACEHOLDER: 1200×630 thumbnail/hero image with project name + tagline.]`

## Field 10 — Testing / "how to run" instructions
```
Prereqs: Docker Desktop (≥12 GB RAM on Apple Silicon), Python 3.11+.
1. scripts/setup_datahub.sh        # DataHub OSS quickstart (GMS :8080, frontend :9002)
2. scripts/demo_up.sh              # Postgres 16 warehouse + schemas + dbt + ingestion
3. scripts/assert_datahub.sh health  # verify GMS is up (HTTP 200)
4. [PLACEHOLDER: exact `metriccourt` CLI invocation for the reconcile + writeback run,
   and the analytics-agent bring-up command — confirm against final CLI before submit.]
Everything has working local defaults; copy .env.example to .env to override.
```

## Field 11 — Team
```
[PLACEHOLDER: team member names + Devpost handles + roles. Owner: <name>.]
```

## Field 12 — Open-source / additional prize opt-ins
- Apache-2.0 licensed, public repo — eligible for any OSS-contribution track. ✅
- `[PLACEHOLDER: confirm which optional DataHub prize tracks to opt into on the live form.]`

---

## Pre-submit checklist (fields that can still block us)
| Field | State | Owner / action |
|---|---|---|
| Video demo URL (hosted) | ⬜ blocking | `[PLACEHOLDER]` — record + upload to YouTube/Vimeo |
| Gallery images / thumbnail | ⬜ blocking | `[PLACEHOLDER]` — capture report + DataHub before/after |
| Team members | ⬜ | `[PLACEHOLDER]` — collect handles |
| Testing CLI invocation | 🟡 | confirm final `metriccourt` command |
| Real-repo scan numbers | 🟡 | pull from WP-17 output when ready |
| "What we learned" prose | 🟡 | write after demo recording |
| Sibling-pair lineage evidence | 🟡 | cite WP-05 assert output |
| Project name / tagline / category | ✅ | final |
| Description / how-we-used-DataHub | ✅ | grounded in committed gate memos |
| Built With / repo URL / license | ✅ | final |

**Do not invent** final reconciliation numbers, scan findings, or a video link. Every ⬜/🟡 above
must be resolved on the live form before submit; the ✅ rows are ready to paste.
