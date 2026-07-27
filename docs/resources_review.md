# Official hackathon resources — what we use, what we skip (reviewed 2026-07-27)

The Devpost resource list points at three things we had not evaluated: the **DataHub Skills**
repo, the **sample datapacks** (`showcase-ecommerce`, `bootstrap`), and the three **sample
datasets** in `datahub-project/static-assets`. This memo is the verdict on each, from reading the
actual repo contents rather than the marketing copy.

**Bottom line:** `showcase-ecommerce` is worth adopting. It ships **four Tableau sheets that
compute revenue over the same table four different ways**, a written canonical definition of the
metric *with* its required filter, and a runbook naming the exact failure mode — i.e. a real,
third-party, Apache-2.0 divergence set with an answer key. The three SQLite sample datasets are
not usable as a corpus. A CLI packaging bug was also found, but it is narrower than it first
looked.

> **Correction (same session).** An earlier draft of this memo concluded that *no* pack contained
> same-metric duplicates, and that `datahub datapack` was dead in every shipped release. Both were
> wrong: the first because only the *sizes* of the Tableau `viewProperties` records were checked
> instead of their SQL, the second because a grep that returned nothing was read as failure when
> the command had in fact succeeded. Both are corrected below against re-verified evidence.

---

## 1. Sample datasets (`static-assets/datasets/*`) — IGNORE as corpus

| pack | on-disk format | ships SQL? | same-metric duplicates? | verdict |
|---|---|---|---|---|
| `nyc-taxi` | `nyc_taxi.db` + `nyc_taxi_pipeline.db` (90 MB each SQLite), `create_db.py`, `add_metadata.py`, `add_lineage.py`, `ingest.yaml` | yes, but as **SQLite DDL inside a Python builder** | **no** | IGNORE |
| `healthcare` | `healthcare.db` (31 MB) + same script set | same | **no** | IGNORE |
| `fiction-retail` | `fiction-retail.db` (99 MB) + same script set | same | **no** | IGNORE |

Evidence — `datasets/nyc-taxi/create_db.py` builds a strictly **linear** three-stage pipeline:
`CREATE TABLE raw_trips` → `CREATE TABLE staging_trips AS SELECT …` → `CREATE TABLE
mart_daily_summary AS SELECT …`, plus two lineage views (`v_staging_from_raw`,
`v_daily_from_stagingfrom`). The planted scenarios are **freshness and data-quality** issues
(`plant_staleness()` deletes recent rows; empty-day rows in the mart) — *not* definitional
divergence. There is exactly one definition of "daily trips", so there is nothing to adjudicate.

There is also no dbt project and no `manifest.json` anywhere in these packs, so
`metriccourt.sources.dbt_manifest.load_assets` has no input. Using them would require both a new
loader **and** hand-planting the divergences ourselves — at which point they are no more "real"
than our own demo project, at much higher cost.

## 2. `showcase-ecommerce` datapack — USE (it is a real divergence set with an answer key)

Registry: `metadata-ingestion/src/datahub/cli/datapack/resources/registry.json` →
`https://raw.githubusercontent.com/datahub-project/static-assets/main/datapacks/showcase-ecommerce/index.json`,
~2.7 MB across `01-definitions.json`, `02-data.json`, `03-context.json`. `02-data.json` is a flat
list of **3,809 aspect records** across Snowflake / dbt / Looker / PowerBI / Tableau; `03-context.json`
carries **18 `document` entities** (54 aspect records).

### The divergence set (verified by reading the SQL)

Four Tableau custom-SQL sheets query the **same table**,
`order_entry_db.analytics.order_details`, and each computes revenue differently:

| sheet (urn suffix) | measure | filter | grain |
|---|---|---|---|
| `37fcfb15…` | `SUM(order_total) AS total_revenue` | **none** | `order_mode` |
| `8bfe7483…` | `SUM(order_total) AS total_revenue` | `WHERE promotion_name IS NOT NULL` | `promotion_name` |
| `4a3af1dd…` | `SUM(line_total) AS total_revenue` | `WHERE category_name IS NOT NULL` | `category_name` |
| `f32082e5…` | `SUM(line_total) AS **total_sales**` | `WHERE category_name IS NOT NULL` | `order_date, category_name` |

That is **P1 (filter)** — three different predicates including none at all; **P2 (join-grain)** —
`order_total` is order-grain while `line_total` is line-item-grain on a denormalized join, so
summing them answers different questions; and **P4 (aggregation/naming)** — the same quantity
called `total_revenue` in one sheet and `total_sales` in another, with `average_order_value`
computed over two different columns. Three of our five patterns, in third-party data we did not
author.

### It ships its own answer key

`urn:li:document:ecomm-metrics` ("Key Metrics Reference") states the canonical definition
verbatim:

```sql
-- GMV (Gross Merchandise Value) — "the headline revenue number"
SUM(order_total) FROM orders
WHERE order_status NOT IN ('Cancelled', 'On Hold')
```

…and goes on to define Net Revenue, AOV, CLV, Return Rate, Fill Rate and more, each with SQL.
**None of the four Tableau sheets applies the `order_status` filter.** A companion runbook
(`urn:li:document:ecomm-runbook-order-count`) names the failure mode in prose: *"Filter mismatch:
Align filter logic across all reports to use `order_status NOT IN ('Cancelled','On Hold')`"*.

This is a labelled evaluation set: a stated canonical definition, four implementations that
diverge from it, and an independent description of what is wrong. We did not plant any of it.

### What it would cost us

The divergence lives in **Tableau `viewProperties.viewLogic`, not a dbt manifest**, so
`sources/dbt_manifest.py` cannot read it. It needs a second source adapter that pulls
`viewProperties.viewLogic` per dataset URN from the catalog and maps the SQLGlot dialect from the
platform (snowflake/postgres are fine; skip the LookML and PowerBI M-query payloads, which are not
SQL). The two dbt models in the pack (`analytics.order_details`, `analytics.order_history`) carry
**raw Jinja** (`{{ source(...) }}`, `{% if is_incremental() %}`) with no `compiled_code` — the
round-2 parse-only failure mode — so they are the weaker half; the Tableau SQL is plain and
parses.

**Recommendation: adopt it as a second corpus, not a replacement.** Keep the hand-built demo
project as the scripted beat (it has verified numbers, 150/215, and a working agent loop); add
showcase-ecommerce as the "and here it is on a catalog we didn't write" segment. That is the
single strongest answer to the "you planted your own bugs" objection. See §6 for the cost call.

## 3. `datahub datapack --help` crashes — CONTRIBUTE (small, real, but narrower than first thought)

Measured on the installed `acryl-datahub 1.6.0.15`:

| command | exit |
|---|---|
| `datahub datapack --help` | **1 — crashes** |
| `datahub datapack list` | 0 (prints both packs) |
| `datahub datapack info showcase-ecommerce` | 0 |
| `datahub datapack load --help` | 0 |

```
Command failed: [Errno 2] No such file or directory:
  '.../site-packages/datahub/cli/datapack/resources/DATAPACK_AGENT_CONTEXT.md'
```

So the feature **works**; what breaks is the group help — the standard way a user discovers the
command — because `datahub/cli/datapack/datapack_cli.py:35` reads that markdown file when
rendering it. Root cause is still a packaging miss:

- upstream `metadata-ingestion/src/datahub/cli/datapack/resources/` contains
  `DATAPACK_AGENT_CONTEXT.md` (3,565 B) and `registry.json` (1,204 B);
- `metadata-ingestion/setup.py` `package_data` (on `master`) lists `"datahub.cli.gql": ["*.gql"]`
  and `"datahub.cli.resources": ["*.md"]` but **never** `datahub.cli.datapack.resources`, so
  neither file lands in the wheel — locally that directory holds only `__init__.py`.
  (`list` still works because the loader falls back to a registry it can reach over the network.)

Fix is one line:

```python
"datahub.cli.datapack.resources": ["*.md", "*.json"],
```

**Still worth filing** — one line, clean repro from a fresh `pip install`, upstream-confirmed root
cause — but bill it honestly as "`--help` is broken", not "the command is dead". It is a smaller
contribution than the `metric-reconcile` skill (§4), so file it as a quick issue+PR and treat the
skill as the headline bonus.

## 4. `datahub-project/datahub-skills` — CONTRIBUTE (WP-21 plan still stands, and is still novel)

The repo is a **Claude Code plugin** (`.claude-plugin/`) with `skills/`, `agents/`, `commands/`,
`standards/`, `tests/`, a `CONTRIBUTING.md`, markdownlint + prettier + pre-commit config, and
release-please versioning. A skill is a directory holding `SKILL.md` (YAML frontmatter:
`name`, `description` with explicit trigger phrases, `user-invocable`, `min-cli-version`,
`allowed-tools: Bash(datahub *)`) plus optional `README.md`, `references/`, `templates/`.
`datahub-quality/SKILL.md` is ~35 KB — these are substantial documents, and they explicitly
separate **Open Source** from **Cloud (Acryl SaaS)** capability tiers.

Existing skills: `datahub-search`, `datahub-quality`, `datahub-lineage`, `datahub-enrich`,
`datahub-setup`, `using-datahub`, `datahub-connector-planning`, `datahub-connector-pr-review`,
`datahub-mfe-create-app`, `datahub-mfe-configure-app`, `load-standards`, `shared-references`.

**There is no metric-reconciliation or duplicate-metric skill.** The WP-21 `metric-reconcile`
skill is genuinely new territory, and `datahub-enrich` is the closest neighbour to model it on —
its SKILL.md does mention "glossary terms — metric definitions, KPI formulas", but as interactive
human curation with no SQL parsing and no divergence evidence, so it does not duplicate the
AST-diff work. Note the bar: trigger-phrase-rich `description`, both deployment tiers addressed,
and multi-agent compatibility (the skills claim to target Cursor / Codex / Copilot / Gemini CLI).

Contribution path: `CONTRIBUTING.md` covers only pre-commit (prettier / markdownlint / ruff),
Conventional-Commit PR titles (CI-enforced) and release-please — there is **no skill template and
no review checklist**. Precedent for a whole new skill is merged PR #16 (`feat: Adding data-quality
skill`), and open issue #55 is a *proposal issue* for a new skill, so the visible path is
**proposal issue → PR**. Caveat worth knowing before betting buffer days on it: every merged PR
sampled is from DataHub/Acryl staff — no external-contributor precedent was found.

## 5. Version note — we are no longer on the pinned CLI

The repo `.venv` now has **acryl-datahub 1.6.0.15** (latest on PyPI is 1.6.0.16); the plan and the
project memory both still say the stack was pinned at **1.3.1.7** at spike-pass. The quickstart
resolves to `v1.5.0.6` images and the full e2e (`scripts/e2e_demo.sh`) is green against it, so
nothing is broken — but "pinned at spike-pass, no upgrades after Jul 26" is no longer literally
true and the README/plan should say 1.6.0.15 before submission.

## 6. Two other official surfaces worth knowing (not blocking)

- **Agent Context Kit** (`datahub-agent-context`, docs.datahub.com/docs/dev-guides/agent-context)
  — a read/write toolbelt (search, entities, lineage, mutations). No SQL analysis, so it does not
  overlap MetricCourt's core; it is already a transitive dependency of the analytics agent.
- **DataHub MCP Server** (`acryldata/mcp-server-datahub`, v0.6.0) — self-hostable against local
  OSS Core via `uvx mcp-server-datahub@latest` + `DATAHUB_GMS_URL`. Its mutation tools (behind
  `TOOLS_IS_MUTATION_ENABLED=true`) are exactly our write-back primitives —
  `create_glossary_term`, `add_terms`, `add_structured_properties`, `add_tags` — plus
  `propose_create_glossary_term` for a governed-review variant. Not worth re-plumbing our working
  SDK path this close to the deadline, but it is the answer if a judge asks "why not MCP?".
- **The overlap to address head-on:** the Analytics Agent's own `/improve-context` proposes doc
  fixes and writes them back. That is the shipped feature a judge will say already does our job.
  The contrast to state explicitly in the video: `/improve-context` writes **LLM-guessed prose**;
  MetricCourt writes a **mechanically proven** canonical definition with reason codes and the
  divergent assets tagged.

---

## Actions

1. **Adopt `showcase-ecommerce` as a second corpus** (§2) — the "here it is on a catalog we didn't
   write" segment. Needs a catalog-side reader for `viewProperties.viewLogic` (~half a day) and a
   clustering vocabulary seeded from `urn:li:document:ecomm-metrics`
   (order / gmv / revenue / aov / return_rate / fill_rate) rather than the SaaS-finance token list
   that found 0 candidates in round 2. **This is a scope call for the deadline — see the note
   below.**
2. **Do not** adopt nyc-taxi / healthcare / fiction-retail as a corpus (§1); at most catalog
   volume. Decision recorded, no further work.
3. **File the one-line `package_data` issue + PR** (§3) — quick, honest, billed as "`datapack
   --help` is broken".
4. **Keep `metric-reconcile` as the headline OSS bonus** (§4): proposal issue first, then PR.
5. Correct the pinned-version claims (README + PLAN.md + memory) to acryl-datahub 1.6.0.15.

**Scope note on (1).** The core demo already works end-to-end on the hand-built project and the
agent loop is measured. showcase-ecommerce is the highest-value *content* upgrade available — it
kills the "you planted your own bugs" objection with a third-party, Apache-2.0 catalog that ships
its own answer key — but it is a new source adapter with 12 days to go, and PLAN.md's droppables
list exists precisely for this kind of call. Recommend timeboxing it to one day and dropping it
cleanly if the reader is not producing findings by then; nothing else depends on it.
