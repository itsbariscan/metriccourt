# Snowplow `dbt-snowplow-unified` scan (WP-realworld, executed 2026-07-17)

Static-AST scan of the flagship Snowplow **unified** web+mobile behavioural package. The pitch was
the "same metric, three definitions" story (web vs mobile vs unified sessions / active-users /
engaged-time). What the corpus actually shows is subtler and, for the tool, more interesting: in the
*unified* package those three definitions are **merged inside single models by Jinja config
branches and `coalesce`**, not spread across three sibling models — so the divergence is real but
lives at a granularity the current cluster harness cannot see. That is itself the headline
tool-gap finding.

Analysis layer: WP-06 `load_assets` + WP-07 `normalize()` (smoke) and WP-17 `cluster_metrics.py`
(divergence hunt). No execution layer — everything below is from the compiled SQL AST plus
hand-reading of the compiled + raw model SQL.

---

## 1. Acquisition record

| field | value |
|---|---|
| target | `snowplow/dbt-snowplow-unified` |
| repo | https://github.com/snowplow/dbt-snowplow-unified |
| commit SHA | `6df7562dbc963d13d58f75d39ca2e3ab2de7d41b` |
| method | **(c-variant) local offline build** — shallow clone → `dbt deps` → build the shipped `integration_tests` project against a **local postgres stub** (seeds emulate the atomic events), then harvest compiled SQL |
| dbt / adapter | dbt-core 1.12.0, dbt-postgres 1.11.0 |
| package deps | `snowplow_utils 1.0.0`, `dbt_utils 1.4.1` (via `dbt deps`) |
| warehouse | none live — local postgres 17 scratch db `mc_snowplow_scan`, seeded from `integration_tests/data/source/*.csv` |
| license | source-available (Snowplow Personal & Academic License 1.0). The package `on-run-start` hook hard-blocks any invocation until `snowplow__license_accepted: true` is set; set locally for the scan only. Snapshot redistribution: scan-local, not shipped downstream. |
| snapshot | `realworld/snapshots/snowplow_dbt_snowplow_unified_manifest.json.gz` (353 KB gz) |

**Why not plain `dbt parse` / `dbt compile`:**
- `dbt parse` emits a manifest but **no `compiled_code`** (0/19 enabled models) — useless for the
  loader, which needs rendered SQL. Snowplow is ~100% Jinja + `adapter.dispatch`, so the loader's
  trivial-jinja fallback cannot render it.
- `dbt compile` on the **root** project fails immediately: the base sessionization model calls
  `run_query` at compile time to introspect atomic event/context columns
  (`relation "atomic.com_snowplowanalytics_..._client_session_1" does not exist`). No atomic data =
  no compile.
- The shipped **`integration_tests`** project is the intended offline path: it seeds `_stg` staging
  tables that stand in for atomic events and enables **web + mobile + IAB + UA + YAUAA + all
  contexts** (`snowplow__enable_web: true`, `snowplow__enable_mobile: true`, `enable_iab: true`, …)
  — exactly the config that lights up the web-vs-mobile branches. Build sequence:
  `dbt deps` → `dbt seed` → `dbt run` (postgres).

**Harvest caveat (honest):** the full `dbt run` gets `PASS=70 ERROR=2` — two postgres-only
execution failures that do **not** affect the compiled SQL:
- `snowplow_unified_sessions_this_run`: `function regexp_match(integer, unknown) does not exist`
  on the incremental re-run (a postgres typing quirk in a dispatched macro),
- a `dbt_utils` equality data-test that aborts `dbt compile` before it finalises the manifest.

dbt still writes fully-rendered SQL to `target/compiled/**` for **all 32** package models regardless
of execution outcome. Final manifest `compiled_code` was therefore assembled by patching each
`model.snowplow_unified.*` node's `compiled_code` from its `target/compiled/.../<file>.sql` (verified
**0** models retain any `{{`/`{%` after the harvest). Coverage: **32/32** product models carry
jinja-free compiled SQL.

Reproduce the taxonomy sweep:
```
.venv/bin/python scripts/realworld_smoke.py \
    realworld/snapshots/snowplow_dbt_snowplow_unified_manifest.json.gz \
    --dialect postgres --max-examples 6 --json /tmp/snowplow_stats.json
```

---

## 2. Parse taxonomy (BEFORE any fix — src/ untouched this run)

Two scopes reported: the whole manifest (75 models, incl. `integration_tests` scaffolding) and the
**32 product models** (`model.snowplow_unified.*`) which are what actually matters.

| metric | whole manifest (75) | product only (32) |
|---|---|---|
| models seen | 75 | 32 |
| **parse-ok** | 58.67% (44) | **68.8% (22)** |
| — of which partial-confidence | 29.33% (22) | 31.3% (10) |
| bail-out (all reasons) | 13.33% (10) | **31.3% (10)** |
| unrenderable-jinja | 28.0% (21) | **0%** |
| **crash** | **0.0%** | **0.0%** |

Bail-out taxonomy is **100% `window_function`** — a *deliberate* WP-07 refusal, no parser accidents,
zero crashes. The 21 whole-manifest unrenderables are all `integration_tests` `*_expected_stg`
scaffolding models (`dbt_utils.union_relations`/`get_relation` in raw_code that never got compiled
because their expected tables don't exist) — none are product models.

**The load-bearing caveat:** the 10 window-function bail-outs are *exactly the metric-bearing
models* —
`sessions_this_run`, `views_this_run`, `base_events_this_run`, `user_mapping`,
`users_sessions_this_run`, `web_vitals_this_run`, `consent_users`, `consent_cmp_stats`,
`app_errors_this_run`, `base_sessions_lifecycle_manifest`. Every one uses window functions
(`row_number() over (partition by session…)` dedup, session-index assignment, first/last-value
passthroughs). **The diff engine is structurally blind to the models where the divergences live** —
all findings below were hand-read from compiled SQL, not surfaced by the engine.

---

## 3. Divergence hunt

`cluster_metrics.py` result:
```
models=75 candidates=0 clusters=0 triaged_findings=0
```
**Zero candidates.** The `METRIC_TOKENS` vocabulary is SaaS-finance-centric
(`revenue/arr/mrr/mau/dau/retention/churn/subscription/…`) and matches **none** of this corpus's
web/product-analytics metric names (`sessions`, `users`, `views`, `engaged_time`, `page_view`,
`web_vitals`). The harness never even formed a cluster. All findings below are hand-triaged from the
compiled AST.

The fixed disclaimer applies to every finding: **Static AST finding — these code paths compute a
similarly named metric with different definitions. This is not a claim that either definition is
wrong.**

---

### CONFIRMED #1 — `engaged_time_in_s`: page-ping estimate (web) vs measured foreground seconds (mobile)

**Model:** `snowplow_unified_sessions_this_run` (and the same fork feeds `views_this_run` and
`users_aggs`, which `sum()` it). One output column, `engaged_time_in_s`, resolved from **two
genuinely different definitions** selected by config.

**Web definition** — a page-ping *heartbeat approximation* (`snowplow__heartbeat`=10s,
`snowplow__min_visit_length`=5s), compiled:
```sql
-- engaged_time_in_s_web
, (10 * (
      count(distinct case when event_name = 'page_ping' and view_id is not null
              then view_id || cast(floor(date_part('epoch', dvce_created_tstamp)/10) as TEXT) else null end)
      - count(distinct case when event_name = 'page_ping' and view_id is not null then view_id else null end)
   ))
   + (count(distinct case when event_name = 'page_ping' and view_id is not null then view_id else null end) * 5)
   as engaged_time_in_s_web
```

**Mobile / screen-summary definition** — the *measured foreground seconds* from the mobile
screen-summary entity, with the web estimate only as fallback (raw, gated by
`snowplow__enable_screen_summary_context`):
```sql
, coalesce(
    ss.foreground_sec,                          -- mobile: measured foreground time
    {% if var('snowplow__enable_web') %}a.engaged_time_in_s_web,{% endif %}  -- web: page-ping estimate
    null
  ) as engaged_time_in_s
from session_aggs a
left join {{ ref('snowplow_unified_session_screen_summary_metrics') }} ss ...
```

**Reason code:** `P1_AGG_DEFINITION` / `P1_METRIC_REDEFINITION` (same column, two definitions —
different *unit of truth*: estimated vs measured; different *source event*: `page_ping` vs
`screen_summary`). Confidence `proven` from source; the host model parses at bail-out (window
function), so this is hand-read only.

**Demo verdict: STRONG.** Ten-second story — "`engaged_time_in_s` on a Snowplow session means two
different things depending on the platform: for web it's *estimated* from 10-second page-ping
heartbeats; for mobile it's the *measured* foreground seconds off the screen-summary context. Same
column, same dashboard, two definitions — and they silently coalesce." This is the flagship
divergence, just realised as an intra-model config fork rather than three sibling models.

---

### CONFIRMED #2 — `session_identifier`: mobile session-context id vs web `domain_sessionid` (session-boundary logic)

**Model:** `snowplow_unified_base_events_this_run` — the shared sessionization key that bounds every
downstream session/user/view metric. Compiled:
```sql
coalesce(
    snowplow_unified_session_context_stg.session__session_id,  -- mobile: tracker session context
    e.domain_sessionid,                                        -- web: 30-min cookie session
    NULL
) as session_identifier
```

**Divergence:** a session's boundary is defined by the **mobile tracker's session-context id** when
present, otherwise the **web `domain_sessionid`** (a client-side, 30-min-inactivity cookie
boundary). These are two different session-boundary mechanisms — client-timeout cookie vs
tracker-issued session — unified under one key by `coalesce` priority. Every downstream
"sessions", "active users per session", and "engaged time per session" metric inherits whichever
boundary won.

**Reason code:** `P2_GRAIN_KEY_DEFINITION`. Confidence `proven`. Honest framing: this is a *by-design
merge*, not two competing model definitions — but it is genuinely two boundary definitions behind
one metric grain, and worth showing as the second beat after #1. The host model bails on window
function, so hand-read only.

**Demo verdict: MEDIUM.** True and crisp, but needs one sentence on what `domain_sessionid` vs the
mobile session context are; best as context for #1.

---

### CONFIRMED #3 (cross-dialect) — one bot filter, three regex operators across dialects

**Macro:** `macros/.../filter_bots.sql`, `adapter.dispatch`'d 5 ways. The *same* bot-exclusion
semantics render as **syntactically different predicates** per warehouse:

| dialect | UA-regex predicate |
|---|---|
| postgres/redshift (`default__`) | `useragent not similar to '%(bot\|crawl\|…\|semalt)%'` (SQL `SIMILAR TO`) |
| bigquery | `not regexp_contains(useragent, '(bot\|…)')` |
| snowflake | `not rlike(useragent, '.*(bot\|…).*')` |
| spark | `not rlike(useragent, '.*(bot\|…).*')` |

Plus an **optional** IAB layer gated by `snowplow__enable_iab`:
`and coalesce(iab__spider_or_robot, False) = False` (spark uses
`(not iab__spider_or_robot = True or iab__spider_or_robot is null)` — a null-handling variant).

So "which visits are bots?" has two independently-toggled definitions — **static UA regex** (always,
if `snowplow__ua_bot_filter`) **vs IAB spider context** (only if `enable_iab`) — and the static-regex
half is written in three different operators depending on the target warehouse.

**Reason code:** cross-dialect `NORMALIZATION_EQUIVALENCE` payload. **Demo verdict: MEDIUM** as a
metric story ("bot filtering = static regex, optionally plus IAB spider check"); **STRONG** as a
parser-hardening exhibit — three operators (`SIMILAR TO` / `regexp_contains` / `rlike`) that must
normalize to one predicate fact for any cross-warehouse metric comparison to hold.

---

## 4. Honest negatives (surfaced, then killed by reading)

- **Web engaged-time is *consistent*, not divergent, between session- and view-level.**
  `pv_engaged_time` computes `(10 * (count(distinct floor(epoch/10)) - 1)) + 5` per view; the
  session-level `engaged_time_in_s_web` is algebraically the sum of that over a session's views (same
  `snowplow__heartbeat`=10, `snowplow__min_visit_length`=5). Tempting as a "5s vs 10s heartbeat"
  finding — **rejected**, the heartbeat/min-visit are the same var on both. Only the *web-vs-mobile*
  fork (#1) is real.
- **All metric marts apply the same bot filter; it is layered, not divergent.** `sessions_this_run`,
  `views_this_run`, `consent_events_this_run`, `web_vital_events_this_run` each apply
  `filter_bots()` (IAB + UA regex) identically; the shared `events_this_run` / `base_events_this_run`
  feed applies **neither** (they only *carry* the `iab__spider_or_robot` column). That is
  defence-at-the-mart-layer by design, **not** a cross-metric divergence. Recorded so the coda is
  honest about precision.
- **`app_id` filtering** is present in the same set of marts but driven by an empty
  `snowplow__app_id` var in this config (no-op). No divergence to claim.

---

## 5. TOOL-GAP list (what this corpus exposed)

1. **Metric-token vocabulary is SaaS-finance-only → 0 clusters on a product-analytics corpus.**
   `METRIC_TOKENS` in `cluster_metrics.py` has no web/behavioural terms, so a flagship
   behavioural-analytics package yields *zero* candidates. Missing at minimum: `session`, `view`,
   `page_view`/`pageview`, `screen_view`, `engaged_time`, `bounce`, `web_vital`, and treating
   `users`/`user` as an active-user metric token. **Highest-value fix for this corpus.**

2. **Unified-package divergences are intra-model config forks, invisible to sibling-clustering.**
   The whole premise of a *unified* package is that web/mobile/unified definitions are merged inside
   one model via `{% if enable_web %}` / `{% if enable_mobile %}` branches and `coalesce(...)` (see
   #1, #2), not split across sibling models. `cluster_metrics` only diffs *across* models, so it
   structurally cannot see the highest-value divergences here. **New mode needed:** detect a single
   output column assigned from multiple config-gated / `coalesce`'d alternative definitions within one
   model (a "definition fork" detector operating on the pre-compile Jinja *and* the compiled
   `coalesce` shape).

3. **Window-function bail-out blinds the engine to precisely the metric-bearing models.**
   10/10 bail-outs are the session/user/view/consent/cwv/web-vitals logic models; every confirmed
   finding is in a bailing model. WP-07's deliberate window refusal means the diff engine currently
   contributes **nothing** on this corpus — the value came entirely from hand-reading. Worth a
   scoped capability: extract `filters` / grain-key / agg-definition facts from the non-window parts
   of a model even when a window elsewhere forces a full-tree bail-out (partial-fact extraction
   instead of all-or-nothing).

4. **Cross-dialect same-semantic predicate normalization (`SIMILAR TO` / `regexp_contains` /
   `rlike`).** `filter_bots` (#3) is a clean, real-world test that the normalizer maps three
   dialect-specific regex operators over an identical pattern to one predicate fact. Good hardening
   fixture; today untested.

5. **Loader can't render `dbt_utils` macros in `raw_code` (minor).** The 21 unrenderable
   `_expected_stg` models use `dbt_utils.union_relations`/`get_relation` that the trivial-jinja
   fallback leaves as `{{ }}`. Not a product-model problem (compile-based acquisition sidesteps it
   entirely), but it confirms the loader's raw_code path is unusable for any macro-heavy package —
   compiled acquisition is mandatory, as used here.

6. **Acquisition ergonomics (process gap, not code).** Getting compiled SQL out of a Snowplow package
   required: license-var acceptance, an `integration_tests` seed+run against a real (if local) db,
   and manual patching of `compiled_code` from `target/compiled/**` because a downstream `dbt_utils`
   test aborts `dbt compile`'s manifest finalisation. A reusable `acquire_compiled_manifest` helper
   (seed → run → harvest `target/compiled` → patch manifest) would make this repeatable for the
   other Snowplow-family packages (web, mobile, media, ecommerce).

---

## 6. Coda

Scan **SCANNED**. Snapshot acquired offline (postgres stub, no warehouse), 32/32 product models with
jinja-free compiled SQL, parse-ok **68.8%**, **0 crashes**, bail-out **100% deliberate
window-function refusal**. `cluster_metrics` found **0** candidates (vocabulary miss). By hand,
**3 confirmed divergences**: (#1, STRONG) `engaged_time_in_s` is a page-ping *estimate* for web but
*measured* foreground seconds for mobile, coalesced into one column; (#2, MEDIUM) `session_identifier`
coalesces the mobile session-context id over the web `domain_sessionid` — two session-boundary
mechanisms under one grain; (#3, cross-dialect) one bot filter rendered as `SIMILAR TO` /
`regexp_contains` / `rlike` across five dialects, with IAB spider check as a separate optional layer.
The dominant lesson is a tool gap, not a content one: **unified packages fork "same metric, N
definitions" *inside* one model via Jinja config and `coalesce`, at a granularity the current
sibling-clustering harness cannot reach** — the single most valuable thing this corpus tells us to
build next.
