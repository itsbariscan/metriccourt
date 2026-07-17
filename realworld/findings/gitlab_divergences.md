# GitLab real-repo divergence hunt (WP-17, executed 2026-07-17)

Static-AST divergence hunt over the archived production GitLab data-team manifest
(`realworld/snapshots/gitlab_manifest_v6.json.gz`, 2709 models, dbt 1.2.3 / snowflake, all models
carrying real `compiled_sql`), running on the WP-10-hardened analysis layer. No execution layer
exists; everything below is derived from the compiled SQL AST only.

Harness: `scripts/cluster_metrics.py` — cluster metric-candidate models by name-token + shared
upstream lineage, pick each cluster's lineage-medoid as provisional canonical, run the WP-09 diff
engine pairwise, then triage to the *scan-scope* filter divergences (a bare `column <cmp> literal`
predicate on a shared base relation — no function wrapper, no subquery) held by a **minority** of
otherwise-parallel siblings. That minority-outlier condition is the honest signal: parallel models
legitimately differ in their *content* filters, but a differing scan-scope predicate changes *which
rows of the shared source* the metric is computed over.

Reproduce:

```
.venv/bin/python scripts/cluster_metrics.py realworld/snapshots/gitlab_manifest_v6.json.gz \
    --dialect snowflake --json /tmp/cluster_report.json
```

## Headline

| metric | value |
|---|---|
| models seen | 2709 |
| metric candidates (name carries a metric token) | 236 |
| clusters (name-sim + shared-lineage components, size ≥ 2) | 20 |
| triaged scan-scope findings (pre-human-triage) | 11 |
| **confirmed divergences (survived hand-reading)** | **2** |
| rejected as by-design (cross-layer / parallel-source) | 2 |

Every fragment below was read by hand in the raw compiled SQL before being called a finding. The
fixed disclaimer applies to all: **Static AST finding — these assets appear to compute similarly
named metrics with different definitions. This is not a claim that either definition is wrong.**

---

## CONFIRMED #1 — SMAU pageviews computed over inconsistent historical windows

**Cluster:** `smau` — the 8 parallel per-product-stage SMAU pageview extracts, all reading
`"PROD".legacy.snowplow_page_views_all`, all with identical output schema (the same three columns
carry `not_null` tests across every stage), each feeding its own `<stage>_smau_events` rollup:

```
verify_ create_ configure_ release_ plan_ monitor_ package_ manage_  (…_snowplow_smau_pageviews_events)
```

**Divergence:** two of the eight floor the base scan at a hardcoded `2019-01-01`; the other six do
not. Same metric (stage SMAU pageviews), different historical coverage — verify and plan silently
drop every pageview before 2019-01-01, the rest keep full history.

| stage model | base-scan date floor |
|---|---|
| `verify_snowplow_smau_pageviews_events` | **`page_view_start >= '2019-01-01'`** |
| `plan_snowplow_smau_pageviews_events` | **`page_view_start >= '2019-01-01'`** |
| `create_` / `configure_` / `release_` / `monitor_` / `package_` / `manage_` | none (`WHERE TRUE`) |

Exact fragments (raw compiled SQL, base scan of `snowplow_page_views_all`):

```sql
-- verify_snowplow_smau_pageviews_events  (and plan_)
WHERE page_view_start >= '2019-01-01'
  AND page_view_start >= (SELECT MAX(event_date) FROM "PROD".legacy.verify_snowplow_smau_pageviews_events)

-- create_snowplow_smau_pageviews_events  (and configure_/release_/monitor_/package_)
WHERE TRUE
  AND page_view_start >= (SELECT MAX(event_date) FROM "PROD".legacy.create_snowplow_smau_pageviews_events)
```

(The `page_view_start >= (SELECT MAX(event_date) …)` conjunct is dbt incremental boilerplate,
identical in kind across all eight — it self-references each model's own table and is *not* the
finding. The `2019-01-01` literal is.)

**Reason code:** `P1_FILTER_MISSING` / `P1_FILTER_EXTRA` (the `2019-01-01` conjunct is present in
2 of 8, absent in 6). Confidence `proven`; both sides parse at `partial` confidence (the
`SELECT *` import CTEs read undocumented snowplow tables), but the finding itself is a literal
predicate that needs no schema resolution.

**Demo verdict: STRONG.** Ten-second story — "these eight sibling models each compute SMAU
pageviews for one product stage; two of them quietly drop all history before 2019, the other six
don't — so the xMAU metric spans different windows depending on the stage." One literal, visible in
the fragment, no SQL expertise required.

---

## CONFIRMED #2 — `manage` SMAU uniquely restricts to `app_id = 'gitlab'`

**Cluster:** same `smau` family of 8.

**Divergence:** `manage_snowplow_smau_pageviews_events` adds a base-scan predicate
`app_id = 'gitlab'` that none of its seven siblings apply. The manage-stage SMAU therefore counts
pageviews from a narrower source scope (only the `gitlab` Snowplow app) than the other stages.

```sql
-- manage_snowplow_smau_pageviews_events
WHERE TRUE
  AND app_id = 'gitlab'
  AND page_view_start >= (SELECT MAX(event_date) FROM "PROD".legacy.manage_snowplow_smau_pageviews_events)
```

**Reason code:** `P1_FILTER_EXTRA` — `app_id = 'gitlab'` present in 1 of 8. Confidence `proven`.

**Demo verdict: MEDIUM.** Crisp and true ("manage additionally filters to app_id='gitlab'; its
seven siblings don't"), but needs one sentence of context on what `app_id` scopes — slightly less
self-evident than the date floor. Best used as the second beat after #1.

---

## Rejected as by-design (honest triage — surfaced by the harness, killed by reading)

The minority-scan-scope heuristic also flagged two `IS_DELETED = FALSE` cases. Both are artifacts,
not divergences, and are recorded here so the coda is honest about precision:

- **`zuora_subscription` vs `zuora_subscription_source` / `_snapshots_source`.** The harness clustered
  a *derived* model with its own *raw source* models (they share the `zuora_excluded_accounts`
  upstream and the name stem). `zuora_subscription` applies `is_deleted = false`; the `_source`
  models are raw passthroughs that don't. That is expected dbt layering (raw → cleaned), not two
  definitions of one metric. **Reject.** (Caveat exposed: name+lineage clustering can group a model
  with its own source; a layer-depth guard would remove this.)
- **`prep_subscription_central_sandbox` vs `prep_subscription_api_sandbox`.** Both apply
  `is_deleted = false`, each on its *own* Zuora sandbox source (`zuora_central_sandbox_*` vs
  `zuora_api_sandbox_*`). The engine flagged `P1_FILTER_MISSING` + `P1_FILTER_EXTRA` only because the
  qualified predicate keys carry different physical table names — identical filter semantics over
  parallel sandbox databases. **Reject** (and these are throwaway sandbox models regardless).

## Coda

Static scan attempted; **two high-confidence un-planted divergences found** in the GitLab SMAU
pageviews family (a 2019 date-floor inconsistency across 2 of 8 parallel stage models, and a
`manage`-only `app_id` scope filter), both demo-worthy, both verified by hand against the raw
compiled SQL. 20 clusters, 236 candidates, 11 machine-triaged findings → 2 confirmed, 2 rejected as
by-design, the remainder collapsing to the same two SMAU divergences under different canonical
orientations. Finding #1 is the recommended coda: comprehensible in ten seconds from a single
literal in the fragment.
