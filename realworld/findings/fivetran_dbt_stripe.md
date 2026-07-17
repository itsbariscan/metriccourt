# fivetran/dbt_stripe real-repo scan (executed 2026-07-17)

Scan of the public **fivetran/dbt_stripe** dbt package (Apache-2.0) — the canonical Stripe
processor-revenue model set, and the keystone of the cross-package revenue-divergence story
(processor **cash** vs subscription **MRR** vs invoice **accrual**). Everything below is derived
from the compiled SQL AST only; there is no execution layer.

**This run did NOT edit `src/`.** Parse taxonomy is reported *before* any fix, per the GitLab
lesson. Findings use DIVERGENT / inconsistency language, never "bug". Disclaimer on every fragment:
**Static AST finding — these assets appear to compute related revenue metrics with different
definitions. This is not a claim that any definition is wrong.**

---

## 1. Acquisition record

| field | value |
|---|---|
| repo | https://github.com/fivetran/dbt_stripe |
| commit sha | `7a2d08e3a50dffdb91a3b0695601cac1387d09ac` (default branch, shallow clone) |
| method | **local compile** — `dbt deps` + `dbt seed` + `dbt compile` in `integration_tests/` |
| adapter / dialect | **postgres 1.11.0** (dbt-core 1.12.0) — the only warehouse adapter in the venv |
| warehouse | throwaway local Postgres 17 DB `mc_stripe_scan` (seeded from the 27 shipped CSV seeds) |
| deps resolved | fivetran_utils 0.4.12, spark_utils 0.3.3, dbt_utils 1.4.1 |
| models compiled | **65 / 65 carry real `compiled_code`** (0 unrendered) |
| snapshot | `realworld/snapshots/fivetran_dbt_stripe_manifest.json.gz` (209 KB) |
| manifest sha256 | `9aa23ec5ebaa1678aa17e22ab1f997843f8f972e007ee5dacd2187580f74758d` |

### Acquisition notes (reproducibility caveats)

- The ranking assumed a **dbt-duckdb** profile. That adapter is **not installed** in the venv
  (`dbt-postgres` only; the `duckdb` PyPI lib is present but not the `dbt-duckdb` adapter). Rather
  than mutate the shared venv, I compiled against a local Postgres seeded from the package's own
  `integration_tests/seeds/*.csv`. This is a *real* compile, so `compiled_code` is fully populated —
  strictly better than the `dbt parse` fallback (parse leaves `compiled_code: null`, forcing the
  loader onto raw-jinja rendering, which the fivetran_utils cross-db macros defeat).
- `dbt parse` alone was tried first and rejected: it produced a manifest with **0/65 compiled_code**.
- 5 source tables (`refund`, `subscription`, `subscription_item`, `subscription_discount`,
  `transfer`) tripped fivetran_utils "table not found → empty staging model" warnings during
  compile. This is the seed-schema-vs-source-schema mismatch in the package's own harness; it does
  **not** blank the compiled SQL of the downstream reports (all 65 still carry full SQL), but the
  affected staging models compile to `limit 0` shells — noted so nobody reads a thin staging AST as
  a real definition.
- Reproduce:
  ```
  .venv/bin/python scripts/realworld_smoke.py realworld/snapshots/fivetran_dbt_stripe_manifest.json.gz \
      --dialect postgres --json /tmp/stripe_stats.json
  .venv/bin/python scripts/cluster_metrics.py realworld/snapshots/fivetran_dbt_stripe_manifest.json.gz \
      --dialect postgres --json /tmp/stripe_clusters.json
  ```

---

## 2. Parse taxonomy (normalize-only smoke, BEFORE any fix)

`scripts/realworld_smoke.py`, dialect `postgres`, 65 models. No unhandled exception escaped.

| metric | value |
|---|---|
| models seen | 65 |
| **%parse-ok** | **86.15%** (56) |
| — of which partial-confidence | 12.31% (8) |
| %bail-out (all reasons) | 13.85% (9) |
| %crash | **0.00%** (0) |
| %unrenderable-jinja | 0.00% (0) |

Bail-out taxonomy:

| class | count | models |
|---|---|---|
| `window_function` | 7 | `stripe__balance_transactions`, `stripe__subscription_item_mrr_report`, `stripe__daily_overview`, `stripe__line_item_enhanced`, `int_stripe__account_rolling_totals`, `int_stripe__account_partitions`, `int_stripe__date_spine` |
| `set_operation` | 1 | `stripe__customer_overview` (top-level `UNION`) |
| `cte_depth` | 1 | `stripe__subscription_details` (CTE inlining depth > 5) |

Partial-confidence parse-ok (8, lower-trust — normalized only after degrading on an incomplete
schema dict; the loader prunes empty-column relations, so unqualified `*`-expanded columns can't be
fully resolved): `stripe__invoice_details`, `stripe__activity_itemized_2`,
`stripe__balance_change_from_activity_itemized_3`, `stripe__payout_itemized_3`,
`stripe__ending_balance_reconciliation_itemized_4`, `int_stripe__incomplete_charges`,
`int_stripe__account_daily`, `int_stripe__deduped_subscription_item`.

**Healthy corpus for the parser** (86% ok, 0 crash, 0 unrenderable) — a cleaner result than GitLab's
first sweep. The cross-db macro SQL (`fivetran_utils`/`spark_utils` dispatch, `dbt_utils.star`,
surrogate keys, date-spine arithmetic) all rendered and parsed. **But see §4** — the bail-out set is
not random: the seven window-function bail-outs are *exactly the seven revenue/balance keystone
models*, so the divergence engine never reaches the definitions this scan most wanted to compare.

---

## 3. Divergence hunt (`cluster_metrics.py`)

| metric | value |
|---|---|
| models seen | 65 |
| metric candidates (name carries a metric token) | 10 |
| clusters (name-sim ≥0.6 + shared-lineage ≥0.3, size ≥2) | **0** |
| triaged scan-scope findings | 0 |

**The automated clusterer found nothing, and that is the correct answer for its design.** This is a
single, internally-coherent package: there are no parallel sibling models computing the *same* metric
over a *shared* base with divergent filters (the pattern the GitLab SMAU/scan-scope triage is built
for). All 10 "candidates" match only because `subscription` is both a metric token *and* a Stripe
**table name** — 8 of the 10 are plain `stg_/int_` staging layers of that table, with disjoint
upstreams, so no lineage edge forms. No false positive was manufactured. Honest negative.

The genuinely interesting divergence here is **cross-concept, not cross-sibling**: the package ships
three different, co-existing definitions of "revenue," none of which the name+lineage clusterer can
relate (different names, disjoint upstreams). Those are hand-documented below as content material,
not as tool-emitted findings.

---

## 4. Content: the three co-existing revenue definitions (hand-read)

All fragments are exact substrings of the compiled Postgres SQL in the snapshot. These are the
keystone rows for the cross-package revenue-divergence set (processor cash vs MRR vs accrual).

### DEFN A — Processor **cash** ("sales"), balance-transaction-typed
`int_stripe__account_daily` (feeds `stripe__daily_overview`). "Sales" is defined by an **enumerated
balance-transaction-type whitelist**, and the enum differs between the *amount* and *count* aggregates:

```sql
sum(case when balance_transaction.balance_transaction_type in ('charge', 'payment')
     ... else 0 end) as total_daily_sales_amount,
sum(case when balance_transaction.balance_transaction_type in ('payment', 'charge')
     ... else 0 end) as total_daily_sales_count,
```
```sql
-- "other transactions" = anything not in the known cash/refund/payout enum:
sum(case when balance_transaction.balance_transaction_type
      not in ('charge','payment','payment_refund','refund','adjustment','payout')
      and balance_transaction.balance_transaction_type not like '%transfer%' ... )
```
Reason codes: **source = balance_transaction (cash, post-fees)**, **filter = enumerated type
whitelist**, **grain = account × day**. This is money that actually moved through the processor.

### DEFN B — Subscription **MRR** (accrual, contracted), interval-normalized
`stripe__subscription_item_mrr_report`. Revenue is the **plan amount normalized to a month**, by a
recurring-interval case — a completely different source (`price_plan` × `subscription_item`) and a
completely different arithmetic than cash:

```sql
case
    when lower(recurring_interval) = 'week'  then ( amount * (52) / nullif((12),0) ) / nullif((coalesce(recurring_interval_count,1)),0)
    when lower(recurring_interval) = 'month' then ( amount )                        / nullif((coalesce(recurring_interval_count,1)),0)
    when lower(recurring_interval) = 'year'  then ( amount )                        / nullif((12 * coalesce(recurring_interval_count,1)),0)
    else null
end as mrr
```
Reason codes: **source = plan/subscription_item (contracted)**, **time = interval-normalized to
month**, **agg = plan amount, not cash received**. Note the week→month factor `52/12` (weeks-per-year
averaged), a modelling choice that will disagree with any GL that prorates by actual days.

### DEFN C — Invoice **accrual** (billed / owed)
`stripe__invoice_details`. Revenue as **invoiced**, carrying both the billed and the collected side
as separate columns — neither reconciles to DEFN A's cash or DEFN B's MRR:

```sql
coalesce(invoice.amount_due,  0) as amount_due,
coalesce(invoice.amount_paid, 0) as amount_paid,
coalesce(invoice.subtotal,    0) as subtotal,
coalesce(invoice.total,       0) as total,
```
Reason codes: **source = invoice (accrual)**, **agg = amount_due ≠ amount_paid ≠ subtotal ≠ total**,
**grain = invoice**.

**Demo-worthiness:** HIGH as *content*. Three tables in one Apache-licensed package that thousands of
companies inherit, all colloquially "Stripe revenue," each a different number: cash cleared, monthly
contracted, invoiced. Perfect setup for "which revenue does your dashboard mean?" This is the
material the ranking flagged — it holds up under hand-reading. **Demo-worthiness as a *tool-emitted*
finding: currently ZERO** — see §5, the engine bails on all three before it can diff them.

---

## 5. TOOL-GAP list (what this corpus exposed)

1. **Window-function bail-out swallows the entire revenue layer (highest-value gap).** The 7
   window-function bail-outs are precisely the 7 keystone report/balance models (MRR, balance
   transactions, daily overview, line-item enhanced, rolling totals, partitions, date spine). The
   divergence engine's reach is *anti-correlated* with business value here: staging models parse,
   revenue models don't. Windows are used for churn-type classification (`lag() over`), running
   balances, and month-partition sequencing — none of which touch the *filter/source/grain* facts
   the diff engine actually compares. **Gap: the normalizer treats any window function as an
   unconditional bail, instead of stripping/ignoring `OVER(...)` clauses that don't participate in
   the semantics being extracted.** Fixing this is the single change that would let MetricCourt
   *emit* the §4 revenue divergences rather than have a human hand-read them.

2. **Cross-concept "revenue" is invisible to name+lineage clustering.** The three revenue defns
   (§4) share the business concept "revenue" but have different model names and *disjoint* upstream
   lineage (balance_transaction vs price_plan vs invoice). The clusterer keys on name-token overlap
   **AND** shared upstreams, so it cannot relate them — 0 clusters. **Gap: there is no notion of a
   semantic/metric synonym set ("sales", "mrr", "amount_paid", "total" → revenue) independent of
   lineage.** For single-package or cross-package revenue-definition comparison, clustering needs an
   output-column / metric-concept signal, not just name + upstream Jaccard.

3. **Metric token = table name → phantom candidates.** `subscription` is in `METRIC_TOKENS` but is
   also a core Stripe table; 8 of 10 "candidates" were staging layers of that table. **Gap: the
   token list has no defense against a token that is a source-table name in the target domain.**
   Consider down-weighting candidates in `stg_`/`int_` layers, or requiring a candidate to be an
   aggregate-bearing (leaf/mart) model.

4. **`set_operation` bail on a top-level `UNION` (`stripe__customer_overview`).** A UNION of
   per-source customer rollups is a legitimate, common mart shape (union of sources / of segments).
   Same class GitLab hit. **Gap: top-level set-ops should be decomposed and each arm normalized,**
   not bailed wholesale.

5. **`cte_depth` bail at depth > 5 (`stripe__subscription_details`).** Real marts nest deeper than 5
   CTEs; fivetran packages routinely chain 6–10. **Gap: the depth-5 inlining cap is too shallow for
   production package SQL** — a corpus-calibrated or iterative-deepening limit would recover this
   model.

6. **Partial-confidence is driven by schema-dict pruning, not SQL complexity.** All 8 partials are
   `SELECT *`-expanded models where the loader pruned empty-column relations, so star-expansion
   couldn't qualify. **Gap (minor):** with a real compile we *have* full relation schemas available
   in the same manifest's `sources`/seeds — the schema dict could be enriched from seed column
   metadata instead of pruned, turning several partials into full-confidence parses.

---

## 6. Honest negatives / non-findings

- **No same-metric sibling divergence exists in this package** — 0 clusters is a true negative, not
  a miss. This is one coherent package, not a multi-team monorepo.
- The §4 revenue-definition differences are **by design** (Stripe genuinely has cash, contracted,
  and accrual views of revenue). They are surfaced as *content* — "these are three different
  numbers people call revenue" — never as an inconsistency-to-fix within this repo.
- The `total_daily_sales_amount` vs `total_daily_sales_count` enum-ordering difference
  (`('charge','payment')` vs `('payment','charge')`) is **cosmetic** — set membership is
  order-independent; the two enums are identical as sets. Flagged and dismissed; do not present it
  as a divergence.
- No incremental-watermark false-materiality traps triggered (this package's marts are table/view
  materialized in the compiled output, not incremental).
