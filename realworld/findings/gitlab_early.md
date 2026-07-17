# GitLab normalize smoke (WP-10, first sweep 2026-07-17, hardened 2026-07-17)

Normalize-only sweep (WP-06 `load_assets` + `build_schema_dict` → WP-07 `normalize()`, no diff
engine) over the **archived production** GitLab data-team manifest —
`realworld/snapshots/gitlab_manifest_v6.json.gz` (dbt 1.2.3, snowflake, generated 2023-07-26,
all models carrying real `compiled_sql`). Runner: `scripts/realworld_smoke.py`
(per-model try/except taxonomy — **no unhandled exception escaped the sweep**).

Repro of the whole sweep:

```
.venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz \
    --dialect snowflake --max-examples 5 --json /tmp/gitlab_stats.json
```

## Real-world hardening (before → after)

The first sweep exposed three failure classes (issues #1–#3). All three are now fixed in
`src/metriccourt/analysis/normalize.py`; the sweep was re-run against the identical manifest.

| metric | before | after |
|---|---|---|
| models seen | 2709 | 2709 |
| **%parse-ok** | **20.38%** (552) | **73.35%** (1987) |
| — of which partial-confidence | n/a | 51.83% (1404) |
| %bail-out (all reasons) | 79.55% (2155) | 26.65% (722) |
| **%crash** (escaped assertion) | **0.07%** (2) | **0.00%** (0) |
| %unrenderable-jinja | 0.00% | 0.00% |

Bail-out taxonomy, before → after:

| reason | before | after | note |
|---|---|---|---|
| `qualify_failed` | 1200 (44.30%) | **2** (0.07%) | ← partial-schema tolerance (#3); the 2 left are the `t.*` case (#1) |
| `window_function` | 564 (20.82%) | 564 (20.82%) | unchanged — deliberate WP-07 refusal |
| `recursive_cte` | 261 (9.63%) | **9** (0.33%) | ← false positive fixed (#2); 9 left are genuine recursion |
| `lateral` | 101 (3.73%) | 101 (3.73%) | unchanged — deliberate refusal |
| `cte_depth` (> 5 levels) | 10 (0.37%) | 27 (1.00%) | rose: import CTEs that used to bail early now genuinely inline past depth 5 |
| `set_operation` | 19 (0.70%) | 19 (0.70%) | unchanged — deliberate refusal |

Net: parse-ok **20.38% → 73.35%**, zero crashes. The remaining 26.65% bail-out is now almost
entirely the three *deliberate* WP-07 refusals (window / LATERAL / set-op ≈ 25.3%) plus genuine
deep-CTE and genuine recursive cases — not parser or policy accidents.

## The three fixes

1. **`t.*` qualified-star projection no longer crashes (#1).** A `SELECT t.*, agg(...) … GROUP BY
   1,2,…` over an undocumented upstream made sqlglot's positional-`GROUP BY` expansion assert
   (`… is not <class Alias>`) because it cannot count an unexpandable star's columns. That bare
   `AssertionError` escaped the `SqlglotError`-only catch. `_qualify_graceful` now catches it and
   returns a clean, human-readable BailOut (`positional GROUP BY references an unexpandable star`).
   Crash → controlled bail-out; the 2 crash models are now the 2 residual `qualify_failed`.
2. **Recursive-CTE false positive fixed (#2).** The dbt import-CTE pattern names a CTE after the
   fully-qualified physical table it reads (`WITH dim_namespace AS (SELECT * FROM
   "PROD".common.dim_namespace)`); the old self-reference check matched on base name alone and read
   the shadow as recursion, bailing 261 models. `_inline_ctes` now treats a table as a CTE
   self-reference / substitution target only when it is a **bare, unqualified** reference
   (`_is_unqualified`: no `db`/`catalog`). A qualified physical table sharing a base name is
   neither. Genuine `WITH RECURSIVE` and genuine bare self-references (e.g.
   `container_namespace_map`'s `full_namespace_path … UNION ALL … FROM full_namespace_path`) still
   bail — the 9 survivors are all real.
3. **Partial-schema tolerance (#3).** Real manifests document only some relations, so an import CTE
   fed by an undocumented upstream leaves columns unresolvable and strict qualify failed the whole
   model (1200 of them). `_qualify_graceful` now retries once with
   `validate_qualify_columns=False, allow_partial_qualification=True` when strict qualify fails.
   **Honesty is preserved, not traded away:** unresolved columns keep their written form, stars stay
   stars — nothing is guessed. Such a model normalizes at **`confidence="partial"`**
   (`NormalizedTree.confidence`), and the runner records it as the `pct_parse_ok_partial` sub-count
   so a lower-trust parse is never silently promoted to a full one. The full-schema path (all 12
   WP-07 equivalence pairs) is untouched — it succeeds on the first attempt and stays `"full"`.

Per-issue reproductions (repro mode):

```
# #1 t.* — now a clean bail, no crash
.venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz \
    --dialect snowflake --only model.gitlab_snowflake.gitlab_dotcom_saml_providers_xf
# #2 import-CTE — now parse-ok
.venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz \
    --dialect snowflake --only model.gitlab_snowflake.mart_event_user_daily
# #3 partial schema — now parse-ok (partial confidence)
.venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz \
    --dialect snowflake --only model.gitlab_snowflake.mart_crm_account_id
```

Regression tests pinning all three (fixtures trimmed from the real compiled SQL above):
`tests/unit/test_realworld_hardening.py`.

## Reading

- The normalizer is **stable** at real-world scale: 2709 production Snowflake models, **0** unhandled
  exceptions (down from 2), parse-ok **73.35%**.
- Of the parse-ok models, ~71% (1404 / 1987) normalized at `partial` confidence — an honest signal
  that GitLab's archived manifest documents columns for only a minority of relations. These are
  usable but coarser; downstream comparisons should weight `confidence` accordingly.
- The residual 26.65% bail-out is dominated by the deliberate WP-07 refusals the diff engine will
  not reason about (windows 20.8%, LATERAL 3.7%, set-ops 0.7%) plus genuine deep-CTE chains (1.0%)
  and genuine recursion (0.3%). Policy accidents (the recursive false positive, over-strict qualify)
  are gone.
- Secondary corpora (same runner, committed snapshots) unchanged in character: mattermost 302 models
  is a parse-time manifest (~63% unrenderable-jinja, macro-heavy) that mostly exercises the loader,
  not the normalizer; the archived-compiled GitLab corpus remains the meaningful one.
