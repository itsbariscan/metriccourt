# Round-2 real-repo scan summary (consolidated 2026-07-17)

Consolidation of this run's five real-repo scans against the ranked scan-target catalog
(`scan_targets_catalog.md`). All findings are **static-AST, hand-read** unless noted; the fixed
disclaimer applies throughout — *these assets appear to compute similarly named metrics with
different definitions; this is not a claim that any definition is wrong.* We use
**DIVERGENT / inconsistency-for-review** language only, never "bug"; incremental-watermark
false-materiality caveats are flagged where the ingredients are present. Source files:
`Tuva_Health__the_tuva_project_.md`, `Velir_dbt_ga4.md`, `snowplow_dbt_snowplow_unified.md`,
`fivetran_dbt_stripe.md`, `fivetran_dbt_netsuite.md`.

## 1. Scanned this round

| target | acquired? | parse-ok % | confirmed findings | demo-worthy? |
|---|---|---|---|---|
| **Tuva Health** (`the_tuva_project`) | ✅ local compile, 742/742 models compiled, sha `5f27818…` | **79.65%** (0 crash, 0 unparseable, 0 qualify-fail — cleanest in corpus) | **1** (member-months at 3 grains) | MEDIUM-STRONG (also the grain-diff feature's motivating example) |
| **Velir/dbt-ga4** | ⚠️ parse-only — `raw_code` only, **no `compiled_code`** (BigQuery compile blocked, no GCP creds) | **10.0%** (76.67% unrenderable-jinja; diff-engine path effectively BLOCKED) | **2** (session-source attribution; session vs session×day grain) | **STRONG** (flagship, MIT = publishable) |
| **snowplow/dbt-snowplow-unified** | ✅ offline postgres build, 32/32 product models jinja-free compiled | **68.8%** product (58.67% whole; 0 crash) | **3** (engaged_time web-vs-mobile; session_identifier; cross-dialect bot filter) | STRONG (#1), MEDIUM (#2/#3) |
| **fivetran/dbt_stripe** | ✅ local postgres compile, 65/65 compiled, sha `9aa23ec…` | **86.15%** (0 crash, 0 unrenderable) | **3** (processor cash / subscription MRR / invoice accrual revenue) | **HIGH as content** ("which revenue does your dashboard mean?") |
| **fivetran/dbt_netsuite** | ✅ committed compiled v12 manifest, 110/110 compiled | **90.0%** (highest; 0 crash) | **4** (income-stmt classification key; grain toggle; join nullability; balance-sheet equity) | STRONG (#1/#2/#4), MEDIUM (#3) |

**Totals: 5 targets acquired, 13 confirmed hand-read divergences.** Uniform headline across all five:
`cluster_metrics.py` auto-surfaced **0** of the 13 — every finding was hand-read. That miss is itself
the round's most important tool signal (see §3).

## 2. Best new content findings (ranked by demo/blog value)

### #1 — GA4 "session source": within-session first-non-direct vs 30-day cross-session last-non-direct  *(Velir/dbt-ga4, MIT — publishable)*

Two staging models hand the *same* session its `source / medium / campaign` from the same upstream,
under materially different attribution rules.

`stg_ga4__sessions_traffic_sources` — first non-direct event **within the session**:
```sql
COALESCE(
  FIRST_VALUE( (CASE WHEN event_source <> '(direct)' THEN event_source END) IGNORE NULLS )
  OVER (PARTITION BY session_key ORDER BY event_timestamp ASC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING),
  '(direct)') AS session_source
```
`stg_ga4__sessions_traffic_sources_last_non_direct_daily` — last non-direct session across a
configurable **30-day window spanning prior sessions**:
```sql
last_value(non_direct_session_partition_key IGNORE NULLS) OVER (
  PARTITION BY client_key ORDER BY session_partition_timestamp
  RANGE BETWEEN {{ var('session_attribution_lookback_window_days', 30) * 24*60*60*1000000 }} PRECEDING
  AND CURRENT ROW)
```
- **Reason codes:** `ATTRIBUTION_SCOPE` + `TIME_WINDOW` (session-scoped first-touch vs 30-day
  cross-session last-non-direct). Hand-assigned — engine produced none; both defns live inside window
  functions (a deliberate WP-07 bail).
- **Why a data team cares:** a purely-direct visit is `'(direct)'` in one column but silently inherits
  a channel from up to 30 days earlier in the other — pick the wrong column and every "direct" session
  changes channel, moving credit (and budget) between marketing channels.

### #2 — Stripe: three co-existing "revenue" definitions in one Apache-2.0 package thousands inherit  *(fivetran/dbt_stripe)*

Three tables, all colloquially "Stripe revenue," each a different number. Exact compiled fragments:
```sql
-- DEFN A  processor CASH (int_stripe__account_daily → daily_overview): enumerated txn-type whitelist
sum(case when balance_transaction.balance_transaction_type in ('charge','payment') ... end) as total_daily_sales_amount
-- DEFN B  subscription MRR (stripe__subscription_item_mrr_report): plan amount normalized to a month
when lower(recurring_interval) = 'year' then ( amount ) / nullif((12 * coalesce(recurring_interval_count,1)),0) ... as mrr
-- DEFN C  invoice ACCRUAL (stripe__invoice_details): billed vs collected as separate columns
coalesce(invoice.amount_due,0) as amount_due, coalesce(invoice.amount_paid,0) as amount_paid,
coalesce(invoice.subtotal,0) as subtotal, coalesce(invoice.total,0) as total
```
- **Reason codes:** cross-concept — `source` (balance_transaction / plan×subscription_item / invoice),
  `time` (as-cleared / interval-normalized month / as-billed), `agg` (cash / contracted / owed).
  Note DEFN B's `52/12` week→month factor will disagree with any GL that prorates by actual days.
- **Why a data team cares:** cash cleared, monthly contracted, and invoiced are three different numbers
  a board deck can call "revenue" — this is the keystone of the cross-package revenue-divergence set.
  **Honesty:** by design (Stripe genuinely has all three views); surfaced as content, never as an
  in-repo inconsistency-to-fix.

### #3 — Snowplow `engaged_time_in_s`: web page-ping *estimate* vs mobile *measured* foreground seconds  *(snowplow-unified)*

One output column on `snowplow_unified_sessions_this_run`, resolved from two definitions by config:
```sql
-- web: heartbeat approximation (10s page-ping, 5s min visit)
, (10 * (count(distinct case when event_name='page_ping' and view_id is not null
    then view_id||cast(floor(date_part('epoch',dvce_created_tstamp)/10) as TEXT) end)
  - count(distinct case when event_name='page_ping' and view_id is not null then view_id end)))
  + (count(distinct ...) * 5) as engaged_time_in_s_web
-- unified column: measured mobile foreground seconds, web estimate only as fallback
, coalesce(ss.foreground_sec, {% if var('snowplow__enable_web') %}a.engaged_time_in_s_web,{% endif %} null) as engaged_time_in_s
```
- **Reason codes:** `P1_AGG_DEFINITION` / `P1_METRIC_REDEFINITION` — same column, different *unit of
  truth* (estimated vs measured) and *source event* (`page_ping` vs `screen_summary`).
- **Why a data team cares:** the same "engaged time" column on the same dashboard means an estimate for
  web and a measurement for mobile, silently coalesced — cross-platform engagement is not comparable.

*(Runners-up not expanded: NetSuite `netsuite__` vs `netsuite2__` income-statement classification keyed
on a label string vs an internal code — STRONG, four-way divergence; Tuva member-months materialized
at person-plan / person-payer / person-month grains off one shared table — MEDIUM-STRONG.)*

## 3. Tool-hardening backlog (consolidated, deduped across all 5 corpora)

Input to the next hardening sprint. Ordered by severity. Each gap lists which corpora exposed it.

| # | severity | gap (deduped) | exposed by | fix direction |
|---|---|---|---|---|
| 1 | **CRITICAL** | `cluster_metrics.METRIC_TOKENS` is SaaS-finance-only → **0 candidates/clusters** on healthcare, web-analytics, and finance corpora; all 13 findings hand-read | all 5 | Make token vocabulary pluggable per-domain (healthcare/web/finance packs), or derive candidate tokens from model-name n-gram frequency instead of a hardcoded list |
| 2 | **CRITICAL** | **Window-function bail-out is anti-correlated with business value** — the bailing models are *exactly* the metric-bearing ones (7/7 Stripe revenue keystones, 10/10 Snowplow metric models, all GA4 attribution, 4 NetSuite v2 rebuilds) | GA4, Snowplow, Stripe, NetSuite | Strip/ignore `OVER(...)` clauses that don't participate in the extracted fact; **partial-fact extraction** (pull filters/grain-key/agg from non-window parts even when a window elsewhere bails); a narrow window-frame comparator (`FIRST_VALUE` vs `LAST_VALUE`, `ROWS UNBOUNDED` vs `RANGE 30d PRECEDING`) emitting `ATTRIBUTION_SCOPE`/`TIME_WINDOW` |
| 3 | **HIGH** | **Engine blind to grain / projection / `DISTINCT` / aggregation-toggle divergence** — no `distinct` field on semantics; diff never compares projection cardinality or `GROUP BY`/`PARTITION BY` key | Tuva, GA4, NetSuite | Extract `DISTINCT` + projection-set cardinality + grain-key facts; add `GRAIN_AGGREGATION_DIVERGENCE` reason class; triage beyond bare `column <cmp> literal` filters |
| 4 | **HIGH** | **Intra-model config-fork / `coalesce` divergence invisible to sibling-clustering** — unified packages merge web/mobile/N definitions inside one model via `{% if %}` + `coalesce`, not across sibling models | Snowplow (structural), Stripe (partial) | New "definition-fork" detector: one output column assigned from multiple config-gated/`coalesce`'d alternatives, operating on pre-compile Jinja *and* the compiled `coalesce` shape |
| 5 | **HIGH** | **Version-suffix / disjoint-lineage sibling miss** — `netsuite__X` vs `netsuite2__X` never edge: name-sim splits on the digit token AND shared-upstream Jaccard is 0 (disjoint `stg_netsuite__*` vs `stg_netsuite2__*`) | NetSuite (also Stripe cross-concept revenue) | Pair models by name-stem (strip trailing digits) **across disjoint lineage** — the exact case the current `min_upstream_jac ≥ 0.3` edge forbids; add a metric-concept/output-column signal + synonym set (`sales/mrr/amount_paid/total → revenue`) independent of lineage |
| 6 | **MEDIUM** | **Metric-as-a-row** — in finance/GL packages "revenue"/"net income" are rows selected by a CASE/filter *inside* a model, not model names; clusterer has no notion of a metric defined by a row selection; new reason codes needed | NetSuite | Add `CLASSIFICATION_MAP_DIVERGENCE`, `JOIN_NULLABILITY_DIVERGENCE`, `WINDOW_LOGIC_DIVERGENCE`; cluster/diff on CASE-map + join-nullability shapes |
| 7 | **MEDIUM** | **`cte_depth > 5` bail too shallow** — production packages chain 6–10 CTEs; blocks Tuva provider-attribution, `stripe__subscription_details`, and all 6 NetSuite finance rebuilds | Tuva, Stripe, NetSuite | Raise/config the inline-depth cap, or a bounded-inline mode that normalizes the top-of-tree CASE/join/agg shape without fully flattening deep import CTEs |
| 8 | **MEDIUM** | **Cross-dialect same-semantic predicate normalization untested** — one bot filter renders as `SIMILAR TO` / `regexp_contains` / `rlike` across 5 dialects (+ a spark null-handling variant) | Snowplow | Normalizer must map the three regex operators over an identical pattern to one predicate fact; add as a hardening fixture |
| 9 | **MEDIUM** | **Run-metadata timestamp-literal false-materiality** — nearly every Tuva model projects `cast('2026-07-17 …' as timestamp) as tuva_last_run` baked from `run_started_at`; two compiles would diff as a changed projection on ~every model (new guise of the incremental-watermark class) | Tuva | Recognize and neutralize run-metadata columns / run-var timestamp literals before comparison |
| 10 | **MEDIUM** | **Incremental-watermark caveat still live** — `netsuite2__income_statement` carries `_fivetran_synced_date >= max(...) - lookback` + `accounting_period_ending >= max(...)`; a future scan-scope pass must treat these as boilerplate, not divergences | NetSuite (ingredients only, did not fire) | Keep the GitLab watermark-suppression rule; extend to `_fivetran_synced`-style conjuncts |
| 11 | **LOW** | **`set_operation` bail on top-level `UNION`** — a legit common mart shape (`stripe__customer_overview`; also GitLab) | Stripe | Decompose top-level set-ops and normalize each arm rather than bailing wholesale |
| 12 | **LOW** | **Parse-only manifest has no `compiled_code`** — warehouse-introspecting BigQuery/Snowplow packages leave the engine blind (GA4 76.67% unrenderable); loader silently falls back to raw-jinja | GA4, Snowplow | Record a "manifest provenance = parse-only / no compiled_code" flag so reporting knows the engine ran blind; accept user-supplied `target/` from a real compile |
| 13 | **LOW** | **Empty `WHERE 1=0` scaffold pollution** — compile-without-data yields 45 identical empty Tuva `data_quality__analytical_key_metric__*` stubs a clusterer would read as a "clean" family | Tuva | Detect empty scaffolds (`WHERE 1=0`, empty `depends_on`, all-`cast(null…)` projection) and drop before clustering |
| 14 | **LOW** | **Partial-confidence driven by schema-dict pruning, not SQL complexity** — `SELECT *`-expanded models degrade because the loader prunes empty-column relations (Stripe 8 partials; NetSuite 70% partial) | Stripe, NetSuite | Enrich the schema dict from seed/source column metadata already in the manifest instead of pruning |
| 15 | **LOW** | **Metric-token = source-table name → phantom candidates** — `subscription` is both a token and a Stripe table; 8/10 candidates were staging layers | Stripe | Down-weight `stg_`/`int_` candidates; require aggregate-bearing (leaf/mart) models |
| 16 | **PROCESS** | **Acquisition ergonomics** — Snowplow needed license-var acceptance + integration_tests seed→run + manual `compiled_code` patching from `target/compiled/**` (a `dbt_utils` test aborts manifest finalisation) | Snowplow | A reusable `acquire_compiled_manifest` helper (seed → run → harvest → patch) for the Snowplow-family and Fivetran packages |

**Positive (no gap):** the loader handled its **first manifest schema v12 / dbt 1.11** corpus
(NetSuite) unchanged via `compiled_code` — not pinned to the old v6 shape. **0 crashes across all 5
corpora** (7,742+ model-parses); every bail-out was a deliberate WP-07 refusal, no parser accidents.

## 4. Catalog status — coverage honesty

Scanned this round: catalog **#1 Tuva, #2 GA4, #3 Snowplow-unified, #4 Stripe, #5 NetSuite** (the top
of the ranked backlog). Prior rounds covered GitLab + Snowflake baseline, Mattermost, jaffle.

**Cataloged but un-scanned, and why:**

| # | target | status / reason un-scanned |
|---|---|---|
| 6 | fivetran/dbt_hubspot | Feasible (Apache-2.0, dbt-duckdb/seed compile). **Not reached** — 147 models = biggest hardening payload; deferred to next sprint as the SCD/window stress corpus |
| 7 | snowplow-web | Feasible; deferred — completes the Snowplow session trio (web page-ping vs GA4 inactivity), lower marginal value after unified already exercised the family |
| 8 | fivetran/dbt_quickbooks | Feasible; deferred — third accounting leg (vs NetSuite/Xero), redundant hardening after NetSuite |
| 9 | snowplow-mobile | Feasible; deferred — cleanest session clash, but unified already covered the mobile branch |
| 10 | fivetran/dbt_shopify | Feasible; deferred — ecommerce revenue leg, queued behind Stripe as the next revenue-divergence anchor |
| 11 | fivetran/dbt_salesforce | Feasible, **fast win (23 models)**; deferred by time only — top candidate for next quick validation run |
| 12 | fivetran/dbt_recharge | Feasible; deferred — subscription-revenue overlap with Stripe/Shopify |
| 13 | Filecoin Data Portal | Feasible (DuckDB-native); deferred — new domain, license verify pending |
| 14 | fivetran/dbt_ad_reporting | Feasible; deferred — heavy deps graph (10+ ad platforms) |
| 15 | snowplow-ecommerce | Feasible; secondary |
| 16 | fivetran/dbt_xero | Feasible; deferred — third income-statement anchor |
| 17 | Cal-ITP data-infra | Feasible (BigQuery parse-only stub). **Caution:** AGPL-3.0 redistribution + single-org call-out — handle content carefully; not for publishable output |
| 18 | Stellar dbt (public) | Feasible (BigQuery stub); deferred — verify LICENSE before scan |
| 19 | Dagster Open Platform | Feasible (Snowflake stub); discounted — Snowflake duplicates GitLab baseline + single-company call-out |
| 20 | CalData (cagov) | Feasible (Snowflake stub); low hardening novelty |
| 21 | **Levers-Labs SOMA** | ❌ **infeasible-until-verified** — unconfirmed whether it compiles / dialect / LICENSE. Promote to top tier if it compiles (would be the ground-truth metric anchor) |
| 22 | **Dune Spellbook** | ❌ **infeasible for a manifest** — DuneSQL/Trino + Spark custom adapter; raw-SQL torture corpus only, LICENSE unconfirmed |
| 23 | ⚠️ dbt_netsuite_source | **SKIP — archived**, merged into dbt_netsuite (staging-only, no business logic) |
| 24 | ⚠️ dbt_fivetran_utils | **Not a target** — macro dependency, no metrics |

**Coverage honesty:** no live-credential targets were attempted (none feasible today). GA4 is the one
partial acquisition this round — a `dbt parse` manifest with `raw_code` only, so its diff-engine path
was BLOCKED (content found by source-read); a real compile needs GCP creds we don't have. Every other
`feasible_now = true` target remains scannable and is deferred by **time/priority, not blockers**,
except SOMA (#21, feasibility unverified) and Spellbook (#22, no obtainable manifest).
