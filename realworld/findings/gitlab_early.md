# GitLab early normalize smoke (WP-10, executed 2026-07-17)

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

## Headline numbers

| metric | value |
|---|---|
| models seen | **2709** |
| %parse-ok (NormalizedTree) | **20.38%** (552) |
| %bail-out (all reasons) | **79.55%** (2155) |
| %unrenderable-jinja | **0.00%** (0 — archived manifest is fully compiled) |
| %crash (unexpected exception, caught by taxonomy) | **0.07%** (2) |

Acceptance check: %parse-ok = 20.38% > 0 ✅; zero unhandled exceptions ✅.

## Bail-out breakdown by reason

| reason | models | % of all models |
|---|---|---|
| `qualify_failed` | 1200 | 44.30% |
| `window_function` | 564 | 20.82% |
| `recursive_cte` | 261 | 9.63% |
| `lateral` | 101 | 3.73% |
| `set_operation` | 19 | 0.70% |
| `cte_depth` (> 5 inlining levels) | 10 | 0.37% |

## Top crash / failure classes (one-line repro each)

Only **one true crash class** surfaced (everything else is a controlled BailOut); the top-3
below therefore covers the crash class plus the two dominant loss classes. One issue filed per
class.

1. **`crash:AssertionError` — qualified star projection (`t.*`)** — 2 models. Canonical
   aliasing asserts every projection is an `Alias`; `SAML_PROVIDERS.*` trips it. →
   [issue #1](https://github.com/bcscorp/metriccourt/issues/1)
   ```
   .venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz --dialect snowflake --only model.gitlab_snowflake.gitlab_dotcom_saml_providers_xf
   ```
2. **`bailout:recursive_cte` FALSE POSITIVE — dbt import-CTE pattern** — 261 models (9.6%).
   Spot-checked: no `WITH RECURSIVE` anywhere; the CTE is named after the physical table it
   selects from (`WITH dim_namespace AS (SELECT * FROM "PROD".common.dim_namespace)`) and the
   detector reads the shadowing as self-reference. Fixing this alone lifts parse-ok toward
   ~30%. → [issue #2](https://github.com/bcscorp/metriccourt/issues/2)
   ```
   .venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz --dialect snowflake --only model.gitlab_snowflake.mart_event_user_daily
   ```
3. **`bailout:qualify_failed` — column resolution too strict on partial schema** — 1200 models
   (44.3%), the dominant bucket (`Column 'X' could not be resolved`). Real manifests only
   document some relations, so `SELECT *` import CTEs from undocumented upstreams cannot be
   expanded. Related gotcha (already worked around in the runner): `build_schema_dict` emits
   empty `{}` column dicts for columnless-but-documented relations, which makes qualify die
   with `Table  must have at least one column` — the runner prunes empty entries before
   normalizing. → [issue #3](https://github.com/bcscorp/metriccourt/issues/3)
   ```
   .venv/bin/python scripts/realworld_smoke.py realworld/snapshots/gitlab_manifest_v6.json.gz --dialect snowflake --only model.gitlab_snowflake.mart_crm_account_id
   ```

## Reading

- The normalizer is **stable** on real-world scale: 2709 production Snowflake models, 0
  unhandled exceptions, crash rate 0.07% (one assert to fix).
- The 20.4% parse-ok floor is dominated by two policy knobs, not parser failures:
  qualify strictness (44.3%) and the recursive-CTE false positive (9.6%). Both have filed
  issues with a concrete direction; together they bound parse-ok potential at ~74% before
  touching genuinely refused constructs (windows/LATERAL/set-ops ≈ 25.3%, which are
  deliberate WP-07 bail-outs the diff engine refuses to reason about).
- Secondary corpora (same runner, committed snapshots): mattermost 302 models — 1.99%
  parse-ok, 62.9% unrenderable-jinja (parse-time manifest, no compiled SQL; macro-heavy);
  jaffle-shop 13 models — 23.1% parse-ok. Parse-time manifests mostly exercise the loader's
  trivial-jinja renderer rather than the normalizer; the archived-compiled GitLab corpus is
  the meaningful one.
