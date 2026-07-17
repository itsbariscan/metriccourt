# Tuva Health (`the_tuva_project`) real-repo scan (executed 2026-07-17)

Static-AST scan over a **freshly compiled** manifest of the open-source Tuva healthcare-claims dbt
project. No execution layer exists; everything below is derived from the compiled SQL AST only. The
fixed disclaimer applies to every finding: **Static AST finding — these assets appear to compute
similarly named metrics with different definitions. This is not a claim that either definition is
wrong.**

## Acquisition record

| field | value |
|---|---|
| target | Tuva Health — `the_tuva_project` |
| repo | https://github.com/tuva-health/tuva |
| clone | shallow (`git clone --depth 1`), commit **`a1f660d9f7361bc3c6356d95f3d3f1c8addad14e`** |
| method | **(b) local compile** — `dbt deps` + `dbt compile` in `integration_tests/` against a **local DuckDB file** (not MotherDuck / not S3). No warehouse, no synthetic data seeded. |
| adapter | `dbt-duckdb` 1.10.1 (installed into the project venv this run), dbt-core 1.12.0 |
| profile | reused `integration_tests/profiles/duckdb/profiles.yml`, `DBT_MOTHERDUCK_CI_PATH` overridden to a local `.duckdb` path |
| manifest | `dbt/manifest/v12.json`, adapter_type `duckdb`, **742 models all carrying real `compiled_code`** |
| manifest sha256 | `5f278187f56bed4e2961ca304a147beec7b2c848998749a48e8a21c29891886b` |
| snapshot | `realworld/snapshots/Tuva_Health__the_tuva_project__manifest.json.gz` (1.2 MB gz) |

Note vs the ranking's planned method: a **full `dbt build` against bundled DuckDB + S3 synthetic
data** was *not* needed to get a compiled manifest — plain `dbt compile` against an empty local
DuckDB populated `compiled_code` for all 742 models, because the core/financial/readmissions marts
reference physical relations directly and do not introspect the catalog at compile time. This is the
cleanest compile in the batch as predicted (0 unrenderable, 0 crash). **Caveat that follows directly
from skipping the data load:** the macro/introspection-driven `data_quality__analytical_key_metric__*`
family compiled to empty `WHERE 1 = 0` scaffolds (see Honest negative #2) — those specific metrics
would need the full `dbt build` with seeded synthetic data to carry real SQL.

Reproduce acquisition:

```
git clone --depth 1 https://github.com/tuva-health/tuva.git      # sha a1f660d
cd tuva/integration_tests
export DBT_MOTHERDUCK_CI_PATH=/abs/path/tuva.duckdb
export DBT_PROFILES_DIR=$PWD/profiles/duckdb
dbt deps && dbt compile        # 742 models, all compiled_code populated
gzip -c target/manifest.json > .../Tuva_Health__the_tuva_project__manifest.json.gz
```

## Parse taxonomy (before any fix — src/ untouched this run)

Runner: `scripts/realworld_smoke.py` (per-model try/except taxonomy — **no unhandled exception
escaped the sweep**).

```
.venv/bin/python scripts/realworld_smoke.py \
    realworld/snapshots/Tuva_Health__the_tuva_project__manifest.json.gz \
    --dialect duckdb --max-examples 6 --json /tmp/tuva_smoke.json
```

| metric | value |
|---|---|
| models seen | 742 |
| **%parse-ok** | **79.65%** (591) |
| — of which partial-confidence | 38.27% (284) |
| %bail-out (all reasons) | 20.35% (151) |
| %crash | **0.00%** (0) |
| %unrenderable-jinja | **0.00%** (0) |

Bail-out taxonomy — **every bail-out is a deliberate WP-07 refusal or genuine deep structure; zero
parser accidents:**

| reason | count | note |
|---|---|---|
| `window_function` | 125 (16.8%) | deliberate refusal — voting/dedup models (`int_*_voting`, `int_patient_remove_duplicates`) |
| `set_operation` | 15 (2.0%) | deliberate refusal — top-level `UNION` (`core__person_id_crosswalk`, provider-attribution rollups) |
| `cte_depth` (> 5) | 11 (1.5%) | genuine deep chains (`cms_hcc__int_*`, provider-attribution step models) |
| `unparseable_sql` | 0 | — |
| `qualify_failed` | 0 | — |

Reading: DuckDB dialect + a same-run compile (no archived-manifest drift) gives the **cleanest parse
profile in the corpus to date** — 0 crash, 0 unparseable, 0 qualify-fail. The 38% partial-confidence
share is concentrated in the `integration_tests`-namespaced passthrough models (undocumented input
schema), consistent with the GitLab partial-schema behaviour; the healthcare mart models themselves
mostly parse at full confidence.

## Divergence hunt

`scripts/cluster_metrics.py` was run first, unmodified:

```
.venv/bin/python scripts/cluster_metrics.py \
    realworld/snapshots/Tuva_Health__the_tuva_project__manifest.json.gz --dialect duckdb
→ models=742 candidates=1 clusters=0 triaged_findings=0
```

**The automated harness found nothing** — see Tool-gap #1. The hunt below is therefore **manual**:
name-inventory for healthcare metric tokens (`pmpm` 45, `member_month` 12, `readmission` 22, `paid`
34, `allowed`, `risk_score`, `numerator`/`denominator`), then hand-reading of the compiled SQL of
each parallel family, cross-checked by driving `extract_semantics` + `compare_asset_to_canonical`
directly on the pairs.

---

### CONFIRMED #1 — "member months" is materialized at three different grains across marts

**Family:** four staging/int models all deriving the member-month unit from the same canonical
`core.member_months`, at **materially different grain**:

| model | projection / dedup | effective grain |
|---|---|---|
| `core__member_months` (canonical) | `person_id, member_id, year_month, payer, plan, …14 cols`, keyed by a surrogate `member_month_key` over `person+member+year_month+payer+plan+data_source` | **person × member_id × year_month × payer × plan** (finest) |
| `cms_hcc__stg_core__member_months` | `SELECT DISTINCT person_id, payer, year_month, data_source` — **drops member_id and plan** | **person × payer × year_month** (coarser; a person in 2 plans in one month collapses to 1 member-month) |
| `provider_attribution__stg_core__member_months` | `SELECT person_id, year_month` — **no `DISTINCT`**, 2 columns only | keeps `core`'s row multiplicity but projects only person+month |
| `ahrq_measures__stg_pqi_member_months` | join to calendar, reformat `year_month`, non-distinct | inherits `core` grain, reformatted key |

Exact fragments (compiled SQL):

```sql
-- cms_hcc__stg_core__member_months
-- Need distinct to deduplicate and remove the plan column
select distinct
    person_id, payer, year_month, data_source, cast('...' as timestamp) as tuva_last_run
from "tuva"."core"."member_months"

-- provider_attribution__stg_core__member_months
select
    person_id, year_month
from "tuva"."core"."member_months"
```

**Why it matters:** member-months is the PMPM/risk-score **denominator**. A CMS-HCC risk score
divides by a person-payer-month count; a provider-attribution measure divides by the (non-dedup'd,
multiplicity-carrying) person-month projection; the financial PMPM mart uses yet the full
person-member-payer-plan grain (`count(1)` in `pmpm_payer`). The same word — "member months" — names
three different denominators.

**Reason code:** grain (projection-set + `DISTINCT` cardinality). **Confidence:** proven by hand;
both sides parse at full confidence. **Honesty caveat:** the CMS-HCC model carries an inline comment
("Need distinct to deduplicate and remove the plan column"), so the coarsening is *intentional and
documented at the staging layer*. It is a genuine cross-mart definition difference in the member-month
unit — exactly the class MetricCourt targets — but it is not a hidden bug; it is an
under-advertised grain choice that silently propagates into different denominators downstream.

**Demo verdict: MEDIUM-STRONG, dual-purpose.** The story ("three marts each redefine the member-month
denominator off one shared table — person-plan, person-payer, and person-month — and nobody reconciles
them") is comprehensible and true. Its extra value: it is **currently invisible to the engine**
(Tool-gap #2), so it doubles as the motivating example for the grain-diff feature.

---

## Honest negatives (surfaced, read, rejected as by-design)

**#1 — `financial_pmpm__pmpm_payer` vs `financial_pmpm__pmpm_payer_plan` are grain siblings, not a
divergence.** Both read the same `pmpm_prep`, both compute **identical** measure definitions for all
~70 paid/allowed columns (`sum(<cat>_paid) / count(1)`), differing only in the `GROUP BY` grain
(`year_month, payer, data_source` vs `+ plan`). This is a correct, expected per-grain rollup pair and
must **not** be flagged. The PMPM denominator (`count(1)` = member-months) is consistent across the
two — a good confirmation that within the financial mart the metric is defined once.

**#2 — the 45 `data_quality__analytical_key_metric__pmpm__*` (+ readmission/member-month analytical)
models are empty stubs in this manifest.** Because we compiled without seeding synthetic data, this
macro-driven family compiled to `select … where 1 = 0` scaffolds with empty `depends_on`. They carry
no real semantics; any clustering that grouped them would see 45 *identical empty* models and report a
false "no divergence." They are excluded from the hunt. Recovering their real SQL requires the full
`dbt build` with seeded data (the ranking's original method).

---

## Tool-gap list (what this corpus exposed)

**#1 — CLUSTERING MISS: metric-token vocabulary is SaaS-only.** `cluster_metrics.METRIC_TOKENS`
(`revenue, arr, mrr, retention, churn, mau, …`) matched **1 candidate / 0 clusters** across a
742-model, metric-dense **healthcare** corpus. Every real metric family — `pmpm`, `paid`, `allowed`,
`member_month(s)`, `readmission`, `encounter`, `risk_score`, `numerator`/`denominator`,
`quality_measure` — is invisible. The entire divergence hunt had to be done by hand. Fix: make the
token vocabulary pluggable per-domain (or derive candidate tokens from name-frequency n-grams instead
of a hardcoded SaaS list).

**#2 — ENGINE BLINDNESS: no grain / projection / `DISTINCT` divergence.** Driving the real engine on
the three member_months pairs returns **zero findings** each:
```
core__member_months  VS  cms_hcc__stg_core__member_months            → findings: []
core__member_months  VS  provider_attribution__stg_core__member_months → findings: []
cms_hcc__…           VS  provider_attribution__…                      → findings: []
```
`extract_semantics` *does* capture `select_aliases` (the projection column set differs:
`{person_id, payer, year_month, data_source}` vs `{person_id, year_month}` vs the 14-col canonical),
but the diff engine never compares projection cardinality, and `SELECT DISTINCT` is **not extracted at
all** (no `distinct` field on the semantics object). So a genuine grain change expressed as
"drop columns + add DISTINCT" is completely silent. The `triage_scan_scope` heuristic only inspects
bare `column <cmp> literal` **filter** predicates — it structurally cannot see a `GROUP BY`/`DISTINCT`/
projection-set grain divergence. This is the single highest-value engine gap this corpus motivates.

**#3 — FALSE-MATERIALITY: run-metadata timestamp literal on nearly every model.** Almost every Tuva
model projects `cast('2026-07-17 19:45:01.392662+00:00' as timestamp) as tuva_last_run` — a
compile-time literal baked from `run_started_at`. Two manifests compiled at different times would
diff as a "changed projection" on ~every model. This is the incremental-watermark false-materiality
class in a new guise (a metadata *literal* rather than a `MAX(event_date)` self-reference). Fix: the
normalizer/diff engine should recognize and neutralize run-metadata columns (`tuva_last_run`,
timestamp literals sourced from run vars) before comparison.

**#4 — CORPUS/ACQUISITION caveat: compile-without-data yields empty `WHERE 1=0` stubs for
macro-driven metrics.** The `data_quality__analytical_key_metric__*` family (45 PMPM + readmission +
member-month analytical models) compiled to empty scaffolds because their macros short-circuit when
the source relation is absent. A clustering pass that ignores this would treat 45 identical empty
models as a "clean" family. Fix: detect empty-scaffold models (`WHERE 1 = 0`, empty `depends_on`,
all-`cast(null …)` projection) and drop them before clustering; and record in the acquisition contract
that introspection-driven metrics need a seeded `dbt build`, not just `dbt compile`, to be analyzable.

## Coda

Manifest **acquired cleanly** (742 models, all compiled, sha `5f27818…`); parse profile is the
**best in the corpus** (79.65% ok, 0 crash, 0 unparseable, 0 qualify-fail, all bail-outs deliberate
refusals). **One confirmed cross-mart divergence** found by hand — the member-month denominator is
materialized at three different grains (person-plan / person-payer / person-month) off one shared
table — plus two honest negatives (a correct PMPM grain-sibling pair; a compile-only empty-stub
family). The automated harness found **nothing** on its own, which is itself the headline result:
this healthcare corpus exposes four concrete tool-gaps, the two highest-value being (#1) the SaaS-only
metric vocabulary and (#2) the engine's blindness to grain / projection / `DISTINCT` divergence — the
exact shape of the one real finding.
