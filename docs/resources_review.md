# Official hackathon resources — what we use, what we skip (reviewed 2026-07-27)

The Devpost resource list points at three things we had not evaluated: the **DataHub Skills**
repo, the **sample datapacks** (`showcase-ecommerce`, `bootstrap`), and the three **sample
datasets** in `datahub-project/static-assets`. This memo is the verdict on each, from reading the
actual repo contents rather than the marketing copy.

**Bottom line:** none of the sample data replaces MetricCourt's demo corpus — none of it contains
two assets computing the same metric differently, which is the only thing our engine adjudicates.
But the review turned up a **shipped-release bug in the DataHub CLI that breaks the very command
the hackathon tells entrants to run**, which is a cleaner open-source contribution than the skill
PR we had planned.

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

## 2. `showcase-ecommerce` datapack — USE AS CATALOG DRESSING ONLY (if at all)

Registry: `metadata-ingestion/src/datahub/cli/datapack/resources/registry.json` →
`https://raw.githubusercontent.com/datahub-project/static-assets/main/datapacks/showcase-ecommerce/index.json`,
~2.7 MB across `01-definitions.json`, `02-data.json`, `03-context.json`. `02-data.json` is a flat
list of **3,809 aspect records** (`status` ×1065, `schemaFieldKey` ×873, `datasetProperties` ×67,
`glossaryTerms` ×85, `globalTags` ×78 …) across Snowflake / dbt / Looker / PowerBI / Tableau.

**It does contain SQL** — 14 records carry `viewProperties`. But on inspection:

- the substantial ones are a single wide `order_details` model, present once as **dbt**
  (`viewLogic` is *raw Jinja*: `FROM {{ source('order_entry', 'orders') }}` — no `compiled_code`,
  which is exactly the parse-only failure mode that gave dbt-ga4 a 10% parse rate in round 2) and
  once as **LookML** (a `view: order_details { dimension: … }` block, not SQL at all);
- the five PowerBI `*_Measures` datasets (`Essential_KPI_Measures`, `Time_Inteligence_Measures`,
  `Customer_Analytics_Measures`, …) have a 94-byte empty `viewLogic` — the DAX is not shipped;
- **no two assets compute the same metric with different logic.** It is a wide denormalized join,
  not a family of competing revenue definitions.

So it cannot feed the diff engine. Its only value would be making the DataHub UI look populated
behind our write-back in the video — and that costs us a catalog full of unrelated entities that
the Analytics Agent would then have to search past. **Recommendation: do not load it into the
demo instance.** If we ever want a busy-looking catalog for B-roll, load it into a *separate*
instance.

## 3. `datahub datapack` is broken in the shipped CLI — CONTRIBUTE (highest-value find)

`datahub datapack load showcase-ecommerce` — the exact command the hackathon resource page gives
entrants — **fails on every subcommand**, including `--help`, in the installed
`acryl-datahub 1.6.0.15`:

```
Command failed: [Errno 2] No such file or directory:
  '.../site-packages/datahub/cli/datapack/resources/DATAPACK_AGENT_CONTEXT.md'
```

Root cause, confirmed on both sides:

- `datahub/cli/datapack/datapack_cli.py:35` reads `…/resources/DATAPACK_AGENT_CONTEXT.md` at
  **command-group construction time**, so the failure is unconditional;
- upstream `metadata-ingestion/src/datahub/cli/datapack/resources/` does contain
  `DATAPACK_AGENT_CONTEXT.md` (3,565 B) and `registry.json` (1,204 B);
- but `metadata-ingestion/setup.py` `package_data` (still on `master`) lists
  `"datahub.cli.gql": ["*.gql"]` and `"datahub.cli.resources": ["*.md"]` and **never**
  `datahub.cli.datapack.resources` — so neither file is packaged into the wheel. Locally that
  directory contains only `__init__.py`.

Fix is one line:

```python
"datahub.cli.datapack.resources": ["*.md", "*.json"],
```

**Why this is the better OSS contribution:** it is small, reproducible, verifiable from a clean
`pip install`, breaks a headline hackathon workflow for *every* entrant, and needs no design
debate — unlike the `metric-reconcile` skill PR (§4), which is a much larger surface to get
accepted inside the buffer days. Recommend opening the issue + PR first, then the skill if time
allows. Both count toward the bonus criterion.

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
skill is genuinely new territory, and `datahub-enrich` is the closest neighbour to model it on.
Note the bar: trigger-phrase-rich `description`, both deployment tiers addressed, and multi-agent
compatibility (the skills claim to target Cursor / Codex / Copilot / Gemini CLI too).

## 5. Version note — we are no longer on the pinned CLI

The repo `.venv` now has **acryl-datahub 1.6.0.15** (latest on PyPI is 1.6.0.16); the plan and the
project memory both still say the stack was pinned at **1.3.1.7** at spike-pass. The quickstart
resolves to `v1.5.0.6` images and the full e2e (`scripts/e2e_demo.sh`) is green against it, so
nothing is broken — but "pinned at spike-pass, no upgrades after Jul 26" is no longer literally
true and the README/plan should say 1.6.0.15 before submission.

---

## Actions

1. **Do not** adopt any sample pack as the demo corpus — keep the hand-built demo project. (done:
   decision recorded here)
2. **Open an issue + PR** on `datahub-project/datahub` adding
   `"datahub.cli.datapack.resources": ["*.md", "*.json"]` to `metadata-ingestion/setup.py`
   `package_data`, with the clean-install repro above. Highest value-per-hour OSS bonus available.
3. Keep the `metric-reconcile` skill PR as the stretch, modelled on `datahub-enrich`'s layout.
4. Correct the pinned-version claims (README + PLAN.md + memory) to 1.6.0.15.
