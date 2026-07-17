# fivetran/dbt_netsuite real-repo scan (executed 2026-07-17)

Static-AST scan over the Fivetran NetSuite accounting-model package. Two goals: (a) find genuine
metric-definition divergences for content, (b) surface parser/clustering gaps to harden the tool.
No execution layer exists; everything below is derived from compiled SQL AST only. This run did
**not** modify `src/` (report phase only).

**Disclaimer (applies to every finding):** *Static AST finding — these assets appear to compute
similarly named metrics with different definitions. This is not a claim that either definition is
wrong.*

---

## 1. Acquisition record

| field | value |
|---|---|
| target | `fivetran/dbt_netsuite` |
| repo | https://github.com/fivetran/dbt_netsuite |
| clone SHA | `986fb90aab6ea658bf15c532a094e4f9d8ada1be` (shallow, default branch) |
| **method** | **(a) committed compiled manifest** — `docs/manifest.json` (a checked-in `dbt docs generate` artifact) |
| dbt version | 1.11.11 |
| manifest schema | `https://schemas.getdbt.com/dbt/manifest/v12.json` |
| generated_at | 2026-06-23T01:09:57Z |
| compiled against | dbt-postgres (`"postgres"."public_netsuite_dev"` relations) → **dialect `postgres`** |
| nodes / models | 235 nodes / **110 models**, **all 110 carry `compiled_code`** |
| snapshot | `realworld/snapshots/fivetran_dbt_netsuite_manifest.json.gz` (226 KB gz) |

**No warehouse, no `dbt deps`, no `dbt parse` needed** — the repo ships a fully compiled manifest in
`docs/`. Method (b) (deps + parse over `integration_tests/` seeds) was available as a fallback but
unnecessary. Acquisition was clean; this is a SCANNED result.

Note for the loader: this is the first **manifest schema v12 / dbt 1.11** corpus in the snapshot set
(GitLab was v6 / dbt 1.2). `load_assets` handled it unchanged via its `compiled_code` preference —
no loader gap. The compiled SQL is real (postgres CI target), not raw-jinja.

Repro:

```
# smoke (parse taxonomy)
.venv/bin/python scripts/realworld_smoke.py \
    realworld/snapshots/fivetran_dbt_netsuite_manifest.json.gz \
    --dialect postgres --max-examples 6 --json /tmp/netsuite_smoke.json
# divergence harness (see honest-negative below — finds nothing here)
.venv/bin/python scripts/cluster_metrics.py \
    realworld/snapshots/fivetran_dbt_netsuite_manifest.json.gz \
    --dialect postgres --json /tmp/netsuite_cluster.json
```

---

## 2. Parse taxonomy (before any fix — `src/` untouched this run)

`scripts/realworld_smoke.py`, dialect `postgres`. Per-model try/except taxonomy — **no unhandled
exception escaped the sweep.**

| metric | value |
|---|---|
| models seen | 110 |
| **%parse-ok** | **90.0%** (99) |
| — of which partial-confidence | 70.0% (77) |
| %bail-out (all reasons) | 10.0% (11) |
| **%crash** | **0.00%** (0) |
| %unrenderable-jinja | 0.00% (0) |

Bail-out taxonomy:

| reason | count | note |
|---|---|---|
| `cte_depth` (> 5 inline levels) | 7 | deep finance rebuilds — see below |
| `window_function` | 4 | deliberate WP-07 refusal — the `netsuite2` running-balance models |

The 11 bail-outs are **exactly the semantically interesting models**, by name:

- `cte_depth`: `netsuite__income_statement`, `netsuite__balance_sheet`, `netsuite__transaction_details`,
  `int_netsuite__transactions_with_converted_amounts`, `int_netsuite2__tran_and_reporting_periods`,
  `int_netsuite2__acctxperiod_exchange_rate_map`, (+1)
- `window_function`: `netsuite2__transaction_details`, `netsuite2__balance_sheet`,
  `netsuite2__income_statement`, `int_netsuite2__tran_with_converted_amounts`

So the diff engine **cannot currently auto-reach a single one of the confirmed divergences below** —
they all live inside models the normalizer bails on (deep-CTE or window). This is an honest,
material tool-gap (see §5), not a crash. The 70% partial-confidence is because the manifest documents
no columns for the raw Fivetran source relations (staging models degrade to partial qualify).

---

## 3. Confirmed divergences (hand-read against compiled SQL)

The divergence axis in this repo is the **two parallel connector-generation families**:

```
netsuite__income_statement    ⟷  netsuite2__income_statement
netsuite__balance_sheet       ⟷  netsuite2__balance_sheet
netsuite__transaction_details ⟷  netsuite2__transaction_details
```

`netsuite*` reads the classic NetSuite Fivetran connector schema (`stg_netsuite__*`); `netsuite2*`
reads the newer NetSuite2.0 / SuiteAnalytics connector schema (`stg_netsuite2__*`). They are gated by
a mutually-exclusive var (`netsuite_data_model` ∈ {`netsuite`,`netsuite2`}), so in any one deployment
only one family runs. **This is DIVERGENT across connector generations by design — not a bug** — but
genuinely material to anyone migrating v1→v2 or reconciling the two: the same headline finance
metrics ("revenue", "net income", "total assets") are rebuilt with different classification keys,
different join nullability, and different grain. Each fragment below was read in the raw
`compiled_code`.

### CONFIRMED #1 — income-statement account classification keyed on different columns *and* different literal vocabularies

The `income_statement_sort_helper` is the CASE that partitions each GL line into the income-statement
sections (Income / COGS / Expense / Other Income / Other Expense) — i.e. it is *what makes a line
"revenue" vs "expense"*. The two families key it on different source columns with disjoint literal
domains:

```sql
-- netsuite__income_statement  (classic: human-readable type_name strings)
case when lower(accounts.type_name) = 'income' then 1
    when lower(accounts.type_name) = 'cost of goods sold' then 2
    when lower(accounts.type_name) = 'expense' then 3
    when lower(accounts.type_name) = 'other income' then 4
    when lower(accounts.type_name) = 'other expense' then 5
    else null end as income_statement_sort_helper

-- netsuite2__income_statement  (v2: internal account_type_id codes)
case when lower(...account_type_id) = 'income' then 1
    when lower(...account_type_id) = 'cogs' then 2
    when lower(...account_type_id) = 'expense' then 3
    when lower(...account_type_id) = 'othincome' then 4
    when lower(...account_type_id) = 'othexpense' then 5
    else null end as income_statement_sort_helper
```

Same five buckets, but v1 matches on `accounts.type_name` (`'cost of goods sold'`, `'other income'`,
`'other expense'`) and v2 on `account_type_id` (`'cogs'`, `'othincome'`, `'othexpense'`). A GL account
whose `type_name`/`type_id` pairing drifts from NetSuite's expected mapping lands in a different
section (or `null`) depending on which family runs.

**Reason code (proposed):** `CLASSIFICATION_MAP_DIVERGENCE` (no existing reason code represents a
CASE-map keyed on a different column). **Demo verdict: STRONG** — one screen, side-by-side, "same
income statement, one keys revenue off a label string, the other off an internal code."

### CONFIRMED #2 — grain divergence: v2 has an aggregation toggle + always `sum()/group by`; v1 is pure transaction-line grain

`netsuite2` carries `var('netsuite2__aggregate_income_statement', false)`. When true it collapses the
model from transaction-line grain to **account × period grain** (drops `transaction_id` /
`transaction_line_id`, sums amounts). Even in the default transaction-level branch, the v2 compiled
SQL emits an aggregate:

```sql
-- netsuite2__income_statement  (compiled, default config)
, -sum(converted_amount_using_transaction_accounting_period) as converted_amount,
  -sum(unconverted_amount) as transaction_amount
... group by 1,2,3,...,33,34

-- netsuite__income_statement  (compiled) — no group by anywhere
, -converted_amount_using_transaction_accounting_period as converted_amount
```

v1 has **no `group by`** and no `sum()` — one output row per transaction line, amount taken directly.
v2 wraps every measure in `sum()` under a 34-column `group by`, and can be switched to a coarser
account/period grain by a var. Two "income statement" tables of different grain and a toggle that
silently changes it.

**Reason code (proposed):** `GRAIN_AGGREGATION_DIVERGENCE`. **Demo verdict: STRONG** — the exact
"internal aggregation toggle creates grain divergence" story the target was picked for.

### CONFIRMED #3 — join nullability: v1 INNER-joins the dimensions, v2 LEFT-joins them

```
-- netsuite__income_statement            -- netsuite2__income_statement
join accounts on ...                     left join accounts on ...
join accounting_periods as reporting...  left join accounting_periods as reporting...
join subsidiaries on ...                 left join subsidiaries on ...
```

v1 drops any transaction line whose account / reporting-period / subsidiary lookup fails; v2 keeps it
with null dimensions. Same base GL lines, different row population in the income statement — a real
completeness divergence, not a cosmetic one. (Both restrict to the primary subsidiary's fiscal
calendar equivalently — v1 via a `where ... = (select fiscal_calendar_id ... where parent_id is
null)`, v2 via an inner `join primary_subsidiary_calendar` — so *that* filter is NOT a divergence.)

**Reason code (proposed):** `JOIN_NULLABILITY_DIVERGENCE`. **Demo verdict: MEDIUM** — true and
crisp, but needs one sentence on why inner-vs-left changes row counts.

### CONFIRMED #4 — balance-sheet equity/retained-earnings defined by entirely different machinery

Same classification split as #1 (v1 `type_name` ×23 vs v2 `account_type_id` ×35), plus a structural
divergence in how the equity section is built:

```sql
-- netsuite2__balance_sheet: selects the retained-earnings account by special code + window,
-- then builds cumulative balances with window functions (over(...), 12× "cumulative")
retained_earnings_accounts as (
  select source_relation, account_number from (
    select ..., row_number() over (order by account_id) as rn
    from accounts where lower(special_account_type_id) = 'retearnings'
  ) ordered where rn = 1
)

-- netsuite__balance_sheet: no special-account selection, no window functions; injects a
-- hardcoded synthetic equity row instead
'Equity' as account_category,
'Cumulative Translation Adjustment' as account_name,
'Cumulative Translation Adjustment' as account_type_name,
```

v2 identifies retained earnings from `special_account_type_id = 'retearnings'` and computes cumulative
balances via `sum() over (...)`; v1 has neither, and synthesizes a fixed "Cumulative Translation
Adjustment" equity line. The equity section of "the balance sheet" is defined differently in kind.

**Reason code (proposed):** `CLASSIFICATION_MAP_DIVERGENCE` + `WINDOW_LOGIC_DIVERGENCE`.
**Demo verdict: STRONG** — headline "total equity is built two different ways" balance-sheet story.

---

## 4. Honest negatives / non-findings

- **The automated harness (`cluster_metrics.py`) found nothing here: `candidates=0 clusters=0
  triaged_findings=0`.** Every confirmed finding above was hand-read. The harness is blind to this
  corpus — see §5. This is the honest headline: a 110-model finance package with four strong
  divergences, zero of them machine-surfaced.
- **These are two connector-generation implementations, not two live definitions of one metric in a
  single pipeline.** Only one family is `enabled` per deployment (`netsuite_data_model` var). Reported
  as DIVERGENT/inconsistency for a migration/reconciliation audience — **not** as a bug and **not** as
  a live in-pipeline contradiction. Weaker than GitLab's SMAU case (where 8 truly-parallel siblings
  ran together); stronger on *depth* of divergence (classification, grain, joins, window logic all at
  once).
- **No incremental-watermark false-materiality trap fired**, but the ingredients are present:
  `netsuite2__income_statement` carries `_fivetran_synced_date >= max(...) - lookback_window` and
  `accounting_period_ending >= max(...)` incremental conjuncts. A future scan-scope pass must treat
  these as boilerplate (as the GitLab lesson established), not divergences.
- **70% of parse-ok models are partial-confidence** — the manifest documents no columns for raw
  Fivetran source relations, so staging models degrade to partial qualify. Usable but lower-trust;
  none of the confirmed findings depend on schema resolution (they are literal CASE/join/aggregate
  shapes).

---

## 5. TOOL-GAP list (what this corpus exposed)

1. **`METRIC_TOKENS` vocabulary is SaaS-tuned and misses finance metrics entirely.** The token list
   (`revenue, arr, mrr, retention, churn, xmau, …`) matched **0** of 110 model names. Finance metric
   names — `income_statement`, `balance_sheet`, `transaction_details`, `general_ledger`,
   `net_income`, `retained_earnings`, `cogs`, `assets`, `liabilities` — are absent. On a whole finance
   package the clusterer produces zero clusters. **Fix:** add a finance token pack (and note that
   `revenue` alone is insufficient — see #2).

2. **Metric-as-model-NAME assumption breaks on accounting models.** Here "revenue" / "net income" are
   **rows inside** `income_statement`, defined by an account-type CASE/filter, not model names. The
   clusterer has no notion of "metric-as-a-value-defined-by-a-CASE-or-filter." It cannot cluster or
   diff a metric that is a *row selection*, which is the entire shape of GL-derived finance metrics.

3. **Versioned-family sibling clustering miss (the big one).** `netsuite__X` ⟷ `netsuite2__X` is the
   canonical same-metric pair, but the harness would never edge them: (a) name-sim splits on the
   `netsuite`/`netsuite2` tokens, and (b) the shared-upstream requirement (`min_upstream_jac ≥ 0.3`)
   is **zero** because the two families read disjoint staging trees (`stg_netsuite__*` vs
   `stg_netsuite2__*`) — no upstream overlap at all. A "version-suffix sibling" heuristic is needed:
   pair models by normalized name-stem (`strip trailing digits`) **across disjoint lineage**, exactly
   the case the current shared-lineage edge forbids.

4. **Scan-scope triage is too narrow for finance divergences.** `is_scan_scope_predicate` only
   represents `column <cmp> literal`. None of the four confirmed divergences are expressible that way:
   they are (a) a CASE-map keyed on a different column, (b) inner-vs-left join nullability, (c) an
   aggregate/grain toggle, (d) window/cumulative logic. **New reason classes needed:**
   `CLASSIFICATION_MAP_DIVERGENCE`, `JOIN_NULLABILITY_DIVERGENCE`, `GRAIN_AGGREGATION_DIVERGENCE`,
   `WINDOW_LOGIC_DIVERGENCE`.

5. **`cte_depth > 5` bail-out blocks the diff engine on precisely the models that carry the metrics.**
   All 6 income-statement/balance-sheet/transaction-detail rebuilds (+ int converted-amount models)
   bail on inline depth; the 4 `netsuite2` rebuilds additionally bail on `window_function`. Net: the
   engine currently reaches **none** of the 6 headline finance models. The refusals are deliberate and
   safe (0 crashes), but a **configurable/raised inline depth** or a **bounded-inline mode** that
   normalizes the top-of-tree CASE/join/aggregate shape without fully flattening deep import CTEs
   would let the engine reach these. Without it, finance repos are hand-read-only.

6. **New manifest schema (v12 / dbt 1.11) — NO gap.** First v12 corpus in the snapshot set; the
   loader handled it via `compiled_code` with no change. Recorded as a positive: the loader is not
   pinned to the old v6 shape.

---

## Coda

Static scan **SCANNED** cleanly (committed compiled v12 manifest, 90% parse-ok, 0 crashes). Four
strong, compiled-verified divergences in the `netsuite` ⟷ `netsuite2` connector-generation families —
income-statement classification key, income-statement grain toggle, dimension join nullability, and
balance-sheet equity construction — **all hand-found, zero machine-surfaced**. The honest takeaway is
the tool-gap: MetricCourt's clusterer is blind to (a) finance metric vocabulary, (b) metric-as-a-row,
(c) version-suffix siblings on disjoint lineage, and its diff engine bails on the deep-CTE/window
models where finance metrics actually live. This corpus is the counterweight the ranking predicted —
and the sharpest hardening signal so far.
