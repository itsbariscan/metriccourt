# WP-10 repos.lock — real-world manifest acquisition (executed 2026-07-17)

Every "method" below was **confirmed by execution** on 2026-07-17 (not by reading docs).
Snapshots are gzipped dbt `manifest.json` files committed under `realworld/snapshots/`;
run them through `scripts/realworld_smoke.py` (it gunzips `.json.gz` transparently).

---

## 1. gitlab-data/analytics (priority) — ACQUIRED (archived published manifest)

- **url:** https://gitlab.com/gitlab-data/analytics (dbt project at `transform/snowflake-dbt/`)
- **pinned commit SHA:** *not available* — the project went **private** between late Feb and
  Jul 2026 (anonymous API returns `404 Project Not Found`; Wayback still shows HTTP 200 on
  2026-02-25). The GitLab handbook dbt Guide still links it as the primary project. Closest
  source-pin: Software Heritage archived the full git repo, latest complete snapshot visit
  **2025-05-14** (`https://archive.softwareheritage.org/api/1/origin/https://gitlab.com/gitlab-data/analytics.git/visits/`).
- **acquisition method that ACTUALLY WORKED (a — published manifest, via archive):**
  ```
  curl -L -o gitlab_manifest.json \
    "https://web.archive.org/web/20230726134003id_/https://dbt.gitlabdata.com/manifest.json?cb=1679795935990"
  ```
  Downloaded 45 MB (44,532,843 bytes), sha256
  `904fc0789a302640950cefa0dcaee9529bb83301708cdcfc7afb3e10ceeae9c7`.
  First curl attempt returned a truncated 141 KB body; retry loop (the Wayback endpoint
  intermittently 500s/truncates on large files) succeeded on attempt 2.
- **methods that FAILED (executed, in order):**
  1. `https://dbt.gitlabdata.com/manifest.json` live → HTTP 302 to
     `projects.gitlab.io/auth?...root_namespace_id=4347861` (GitLab Pages access control on
     the `gitlab-data` group); following the chain with a cookie jar dead-ends at
     `gitlab.com/users/sign_in` behind Cloudflare (403). Members-only since ~Mar 2026.
  2. `GET /api/v4/projects/gitlab-data%2Fanalytics` anonymous → `404 Project Not Found`
     (project private), so no CI-artifact route and no `git clone` / `dbt parse` route either.
- **manifest snapshot:** `realworld/snapshots/gitlab_manifest_v6.json.gz` (3.7 MB gz, sha256
  `4e65dec78677a376077e80f518c89d3143bc6ccef4d818e9dd57bf46392352d8`)
- **manifest facts:** dbt 1.2.3, manifest schema v6, adapter `snowflake`,
  `generated_at 2023-07-26T12:01:14Z`, invocation_id `e0e9955d-1da0-4cb2-964a-2461714105ad`.
  **2709 model nodes, 2709 with `compiled_sql`** (a real production compile, not a parse stub),
  4864 tests, 95 snapshots, 41 seeds.
- **fixture:** `tests/fixtures/manifests/gitlab_snippet.json` — already present (committed by
  an earlier packet), kept as-is.

## 2. mattermost/mattermost-data-warehouse — ACQUIRED (dbt parse)

- **url:** https://github.com/mattermost/mattermost-data-warehouse (dbt project at
  `transform/mattermost-analytics/`)
- **pinned commit SHA:** `61af2424d790a8f83267f2b9ee12589fd32bcfa9` (shallow clone of default
  branch `master`, 2026-07-17)
- **acquisition method that ACTUALLY WORKED (b — dbt deps + dbt parse):**
  - no published dbt docs/manifest found for this project (method (a) not available);
  - throwaway Python 3.12 venv + `dbt-snowflake==1.12.0` (project profile is `snowflake`;
    **gotcha:** plain `pip install dbt-snowflake` fails on this machine building `cryptography`
    from source (Rust/OpenSSL); fix = `pip install --only-binary cryptography,cffi,pyarrow dbt-snowflake`);
  - stub `profiles.yml` with `type: snowflake` and dummy account/user/password/db/wh (parse
    never connects);
  - `dbt deps && dbt parse --profiles-dir <stub>` → exit 0, `target/manifest.json` 6.7 MB.
    Deprecation warnings only (PropertyMovedToConfig x126, MissingArguments x88, etc.).
- **manifest snapshot:** `realworld/snapshots/mattermost_manifest.json.gz` (481 KB gz, sha256
  `f7d5f9718075450a6c193980886461d85386160b4727cdcad37cebf86fd161c8`)
- **manifest facts:** dbt 1.12.0, adapter `snowflake`, 302 models, 460 tests. NOTE: this is a
  **parse-time** manifest — models carry `raw_code` (jinja), no `compiled_code`; the loader's
  trivial-jinja renderer resolves ~37% of models, the rest flag `metriccourt_unrenderable`
  (macros like `dbt_utils.*`). Smoke: 1.99% parse_ok, 0 crashes (see `realworld/findings/`).

## 3. dbt-labs/jaffle-shop (smoke) — ACQUIRED (dbt parse)

- **url:** https://github.com/dbt-labs/jaffle-shop
- **pinned commit SHA:** `08ef1d578de5b55f226aae34f30d7077df8e9f35` (shallow clone of default
  branch `main`, 2026-07-17)
- **acquisition method that ACTUALLY WORKED (b — dbt deps + dbt parse):**
  - no published manifest (dbt Cloud project, docs not public);
  - repo venv (`.venv`, dbt-core 1.12.0 + dbt-postgres 1.11.0) + stub `profiles.yml`
    profile `default`, `type: postgres` pointing at localhost:5433 (parse never connects);
  - `dbt deps && dbt parse --profiles-dir <stub>` → exit 0, `target/manifest.json` 1.2 MB.
- **manifest snapshot:** `realworld/snapshots/jaffle_shop_manifest.json.gz` (112 KB gz, sha256
  `ea17ec30e66e6af424c567fbd58f73f4284f4bcdec57ebb775484f6654ec893e`)
- **manifest facts:** dbt 1.12.0, 13 models (parse-time manifest, raw_code + jinja).
  Smoke: 23.08% parse_ok, 0 crashes.

---

**Status vs the Jul 26 gate:** all three repos ACQUIRED with an executed method — nothing
demoted to stretch. Repro for any sweep:
`python scripts/realworld_smoke.py realworld/snapshots/<name>.json.gz --dialect snowflake`
(jaffle: `--dialect postgres`).
