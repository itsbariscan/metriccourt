# MetricCourt — Final Master Plan (v3, post-attack-review)

Final master plan. Produced from `plan_merged.md` (GPT-5.5 + Claude drafts, merged 2026-07-17) with
**every BLOCKER and MAJOR finding from the hostile review applied, plus all seven MINOR fixes** (they
were cheap). This document is self-contained: it carries the calendar, the domain interfaces, the
work-packet table, and the execution protocol. Standalone per-packet prompts live in `PACKETS.md`
(same directory); the packet table in §11 is the authoritative index.

---

## 0. Applied fixes (attack finding → resolution)

| # | Sev | Resolution in this plan |
|---|-----|---|
| 1 | BLOCKER | Scope cut to **2 metrics × 5 patterns = 12 models** (orders metric dropped); **WP-12 execution layer CUT** (§11.1); video drafting moved into Aug 1–7 (WP-19b). |
| 2 | BLOCKER | Pivot gate moved to **Sunday Jul 26 evening**; explicit slip rule: max 48 h, auto-pivot Tue Jul 28 evening (§13). |
| 3 | BLOCKER | New **WP-03b agent smoke, Jul 18–19 = gate input C**: install + quickstart + one grounded question against the toy catalog before any engine work is bet on it. |
| 4 | MAJOR | WP-10 rescoped to **normalize-only smoke** (needs only WP-06+WP-07); full-engine real scan moved entirely to WP-17. |
| 5 | MAJOR | Frozen **mart SQL spec sheet** (§5.4) is a shared input to both WP-04 and WP-05; WP-05 acceptance re-runs `test_seed_numbers.py`. |
| 6 | MAJOR | WP-08 deps corrected to WP-05+WP-06+WP-07; **compiled-SQL fixtures committed** so goldens regenerate offline. |
| 7 | MAJOR | WP-06 deps corrected to WP-02+WP-05; frozen toy `manifest.json` committed as fixture by WP-05. |
| 8 | MAJOR | `domain.py` is **draft-stable after WP-02, hard-frozen at the Jul 26 gate** (after the WP-03/WP-03b memos), not before. |
| 9 | MAJOR | duckdb CI test restricted to **arithmetic-only models**; tz-sensitive numbers asserted only in the Postgres integration test; `expected_numbers.yml` carries `verified_by: duckdb|postgres` per model (§5.5). |
| 10 | MAJOR | `platform_instance: metriccourt` set in **both** ingestion recipes; sibling-pair assertion scripted (`scripts/assert_datahub.sh`), exercised in WP-01 and re-run in WP-05 (§7.1). |
| 11 | MAJOR | WP-01 acceptance is fully **executable** (installs, `--version`, curl asserts); Docker RAM requirement for Apple Silicon recorded in README (§11, WP-01). |
| 12 | MAJOR | Gate input A is an **executable binary checklist**; structured properties explicitly optional (§13.1). |
| 13 | MAJOR | Gate input B thresholds: **≥1 detection per pattern family, ≥8/10 divergent models, zero false codes on canonicals** — not all-or-nothing (§13.2). |
| 14 | MAJOR | **Pre-committed pivot fallback** written into `docs/pivot_gate_2026-07-26.md` before the gate: glossary-only canonical-metric registry (§13.4). |
| 15 | MAJOR | New **WP-19b video rough cut by Aug 6**; Aug 8–9 is edit-and-upload only. |
| 16 | MAJOR | New **WP-20a Devpost draft on Aug 1**: create the entry, enumerate every required field (incl. publicly hosted video URL). |
| 17 | MAJOR | Real-repo **manifest acquisition confirmed and pinned during Jul 20–26** (WP-10) before any demo content is bet on it; per-repo method + SHA in `realworld/repos.lock.md`. |
| 18 | MINOR | WP-01 UI check replaced by GraphQL search curl asserting a known URN. |
| 19 | MINOR | WP-17 acceptance = schema-valid `findings.json` + `parsed_files > 50` + UNKNOWN-rate reported; un-planted divergence is a stretch goal, not acceptance. |
| 20 | MINOR | WP-18 fresh-clone check = clean container / cloud-agent session with empty home dir, README-only. |
| 21 | MINOR | WP-14 "cites the glossary term" = case-insensitive substring match of `MetricCourt.revenue` or the term URN in agent stdout, recorded in `expected_mentions_hit`. |
| 22 | MINOR | Realistic, pattern-free `schema.yml` descriptions on all divergent models folded into WP-05. |
| 23 | MINOR | Minimal `ci.yml` + import-linter config + Makefile folded into WP-02 — layering enforced from day 2, not August. |
| 24 | MINOR | `make regen-goldens` target + rule: regenerated golden diffs reviewed line-by-line in the integrating PR (§12.4). |

---

## 1. Scope (post-cut)

**Committed:** 2 metrics (**revenue**, **active_users**) × 5 divergence patterns (P1 filters,
P2 join grain, P3 time window, P4 aggregation, P5 source table) = 10 planted-divergent models +
2 canonicals = **12 mart models**; SQLGlot-based deterministic diff engine; DataHub write-back
(glossary term, tags, sentinel docs, structured props where supported); Analytics Agent before/after
loop; self-contained courtroom HTML report; one real-repo static-scan coda (GitLab priority).

**Explicitly cut (pre-declared, not a slip):**
- **orders** metric and its 6 models (the seeds still contain the orders trap rows — revenue uses them).
- **WP-12 execution layer** (`execution/`, live Postgres evidence queries). The report's evidence
  section instead renders **seed-verified numbers** from `demo/expected_numbers.yml` (verified by CI
  tests against the seeded warehouse), labeled honestly as such. `ExecutionSample` stays in `domain.py`
  as the carrier type; live execution is a stretch goal only if everything else is green by Aug 5.
- P3_BOUNDARY as a planted demo model — covered by unit fixtures only (§5.4).

**Droppables under schedule pressure (in drop order):** mattermost repo → WP-21 OSS bonus →
third real repo entirely → live agent demo replaced by pre-recorded before/after stills.

**Hour budget:** Jul 18 – Aug 10 at 10–12 h/wk ≈ 34–40 h human/claude time. Post-cut load:
11 claude-tagged packets × ~2 h integration + ops + video ≈ 30–34 h. Fits with thin slack; the
droppables list is the pressure valve.

---

## 2. Calendar

| Window | Days | Packets (in order) | Milestones / gates |
|---|---|---|---|
| **Jul 18–19** | Sat–Sun (spike weekend) | WP-01 env-up, WP-02 core-domain, WP-03 writepath-spike, WP-03b agent-smoke | **Gate inputs A + C recorded by Sun evening.** `acryl-datahub` + quickstart image pinned the moment WP-03 passes. |
| **Jul 20–26** | Mon–Sun (build week 1) | WP-04 seed-data, WP-05 dbt-models, WP-06 manifest-loader, WP-07 normalize, WP-08 extract, WP-09 rules+diff, WP-10 real-scan-smoke | **PIVOT GATE Sun Jul 26 evening** (§13). `domain.py` hard-freezes at the gate. Slip rule: ≤48 h; not green by Tue Jul 28 evening → auto-pivot to §13.4 fallback. |
| **Jul 27–31** | Mon–Fri (build week 2) | WP-11 cli+orchestrator, WP-13 writeback, WP-15 narrate, WP-14 agent-loop | Agent-loop success rate measured (5 runs) **this week**, not demo week. |
| **Aug 1–7** | Sat–Fri (polish week) | WP-20a devpost-draft (**Aug 1**), WP-16 report, WP-18 e2e+ci, WP-17 real-repos (triage by **Aug 4**), WP-19 rehearsal (by **Aug 5**), WP-19b video rough cut (by **Aug 6**) | Every demo claim traceable to a committed artifact by Aug 7. |
| **Aug 8–10** | Sat–Mon (buffer) | WP-20 submission (**submit Aug 9**), WP-21 oss-bonus (stretch, only if WP-20 done) | Devpost live with public video URL Aug 9; Aug 10 is pure buffer. |

---

## 3. Repo layout

```text
metriccourt/                          # public from day 1, Apache-2.0
  LICENSE
  README.md                           # quickstart, arch diagram, honest-limits section, Docker RAM note
  pyproject.toml                      # hatchling; python >=3.11; extras: [datahub],[dbt],[llm],[report],[dev]
  constraints.txt                     # frozen the day WP-03 passes; never `pip install -U` after Jul 26
  Makefile                            # test / lint / regen-goldens / demo-up / e2e
  .env.example
  .importlinter                       # layering contract (WP-02, enforced in CI from day 2)
  .github/workflows/ci.yml            # unit tests + import-linter on every push (WP-02); --no-llm toy run added in WP-18

  src/metriccourt/
    __init__.py
    cli.py                            # typer: run / scan-repo / writeback / report
    config.py                         # pydantic-settings, env-driven
    domain.py                         # ALL cross-layer pydantic types (§4). Draft-stable after WP-02; FROZEN at Jul 26 gate.
    orchestrator.py                   # run_metriccourt() — the only module that touches every layer

    analysis/                         # PURE: imports only domain + sqlglot. No network, DB, LLM.
      normalize.py                    # SQLGlot normalization pipeline (§6.1)
      extract.py                      # normalized AST -> SqlSemantics (§6.2)
      semantics.py                    # TableProfile, classify_filter_concept
      fragments.py                    # fragment -> best-effort source-line matching

    diff/                             # PURE: deterministic P1-P5 rules (§6.3)
      engine.py                       # compare_asset_to_canonical(); rule order P5→P2→P1→P3→P4
      p1_filters.py  p2_join_grain.py  p3_time_window.py  p4_aggregation.py  p5_sources.py

    sources/
      dbt_manifest.py                 # manifest.json -> list[MetricAsset]; manifest-driven ref resolution (§10)
      datahub_search.py               # DataHub search + lineage -> candidate URN set

    datahub/
      client.py                       # adapter hiding SDK-v2 vs graph+emitter (§7)
      urns.py                         # URN construction/mapping (version-sensitive, quarantined here)
      writeback.py                    # glossary term, tags, docs, structured props
      graphql.py                      # GraphQL fallback queries (Option B only)

    llm/
      client.py                       # OpenAI-compatible: base_url/model/api_key from env
      narrator.py                     # narrates already-decided findings; never decides
      templates.py                    # deterministic --no-llm text for EVERY reason code
      prompts.py

    report/
      html.py                         # render_html_report(RunResult, out_dir) -> Path (single self-contained file)
      templates/verdict.html.j2
      assets/court.css                # inlined at render time

    realrepo/
      scanner.py  jinja_preprocess.py  cluster.py

    analytics_agent.py                # subprocess wrapper around verified `analytics-agent` CLI

    util/logging.py  util/paths.py

  demo/
    docker-compose.yml                # postgres:16
    dbt/
      dbt_project.yml  profiles.yml
      macros/generate_schema_name.sql
      seeds/{orders,order_items,payments,users,sessions,pageviews,user_activity_events}.csv
      models/
        sources.yml
        staging/stg_*.sql + schema.yml          # 7 staging views
        marts/
          revenue/{fct_revenue,rev_ops,rev_items,rev_growth,rev_gross,rev_pay}.sql + schema.yml
          active_users/{fct_active_users,au_all,au_evt_join,au_local,au_rows,au_events}.sql + schema.yml
    recipes/{postgres.yml,dbt.yml}    # BOTH set platform_instance: metriccourt (fix #10)
    mart_spec.md                      # frozen §5.4 SQL spec sheet — shared input of WP-04 AND WP-05 (fix #5)
    expected_findings.yml             # planted pattern per model — read by TESTS only, never the analyzer
    expected_numbers.yml              # frozen headline numbers per model, each with verified_by: duckdb|postgres
    questions.yml                     # Analytics Agent demo questions + expected_mentions

  configs/
    metriccourt.demo.yml  real_repos.yml

  scripts/
    demo_up.sh                        # compose up → dbt seed+build → datahub ingest both recipes → banner
    e2e_demo.sh                       # full loop: run → writeback → agent → open report; idempotent, <10 min
    setup_datahub.sh
    assert_datahub.sh                 # health curl + GraphQL URN search + dbt/postgres sibling-pair check (fix #10, #18)
    clone_real_repos.sh

  spikes/
    writeback_spike.py                # WP-03 throwaway; tests Option A AND Option B
    agent_smoke.md                    # WP-03b findings: config keys, grounding result (gate input C)

  realworld/
    repos.lock.md                     # per-repo: url, pinned SHA, manifest acquisition method (confirmed, executed)
    findings/                         # per-repo JSON + triage notes

  tests/
    conftest.py
    fixtures/
      sql/                            # normalize fixture pairs + bail-outs
      sql/compiled/                   # frozen compiled SQL of all 12 toy marts (fix #6 — goldens regenerate offline)
      manifests/toy_manifest.json     # frozen toy manifest (fix #7)
      manifests/gitlab_snippet.json
      semantics/                      # 12 golden SqlSemantics JSONs
    unit/
      test_domain_serialization.py
      test_seed_numbers.py            # duckdb over seed CSVs — ARITHMETIC-ONLY models (fix #9)
      test_dbt_manifest.py
      test_sql_normalize.py
      test_semantics_extract.py
      test_p1_filters.py … test_p5_sources.py
      test_diff_engine_golden.py
      test_no_llm.py
      test_report_render.py
    integration/                      # -m integration: needs docker (pg + datahub)
      test_demo_dbt_build.py          # asserts ALL of expected_numbers.yml incl. tz-sensitive models (fix #9)
      test_datahub_writeback.py

  examples/
    revenue_verdict/{index.html,run_result.json}
    real_gitlab.html

  docs/
    pivot_gate_2026-07-26.md          # gate checklists + PRE-COMMITTED fallback paragraph (fix #14), written BEFORE the gate
    demo_script.md
    devpost_checklist.md              # every required Devpost field, copied from the live form (WP-20a)
    agent_loop.md                     # WP-14 measurements
    rfc_metric_definition_aspect.md
```

Opinionated choices: **typer** (CLI), **pydantic v2** (`domain.py` — its JSON dump *is* the
inter-packet interface), **Jinja2** (HTML), **sqlglot pinned** (whatever version the WP-07 spike
validates, never floated mid-hackathon). Layering enforced by an import-linter contract **in CI from
WP-02 onward** (fix #23): `analysis`/`diff` import only `domain` + sqlglot; `datahub`/`report`/`llm`
import `domain` and never each other; `orchestrator.py`/`cli.py` are the only glue; `realrepo/`
reuses `analysis`+`diff` only.

---

## 4. Core domain types (`src/metriccourt/domain.py`)

Pydantic v2, `model_config = ConfigDict(frozen=True)`. **Freeze rule (fix #8):** draft-stable after
WP-02 merges (packets code against it); amendments allowed only via a claude-owned PR that updates
every dependent, and only to incorporate WP-03/WP-03b spike findings (`DataHubWritebackResult`,
`AgentResult` are the expected amendment targets); **hard-frozen at the Jul 26 gate.**

```python
class Pattern(StrEnum):
    P1_FILTER = "P1_filter_difference"
    P2_JOIN_GRAIN = "P2_join_grain_difference"
    P3_TIME_WINDOW = "P3_time_window_difference"
    P4_AGGREGATION = "P4_aggregation_difference"
    P5_SOURCE_TABLE = "P5_source_table_difference"

class ReasonCode(StrEnum):
    P1_FILTER_MISSING = "P1_FILTER_MISSING"
    P1_FILTER_EXTRA = "P1_FILTER_EXTRA"
    P2_GRAIN_FANOUT = "P2_GRAIN_FANOUT"
    P3_TIME_COLUMN = "P3_TIME_COLUMN"
    P3_TIMEZONE = "P3_TIMEZONE"
    P3_BOUNDARY = "P3_BOUNDARY"
    P4_AGG_FUNC = "P4_AGG_FUNC"
    P4_AGG_ARG = "P4_AGG_ARG"
    P4_DISTINCTNESS = "P4_DISTINCTNESS"
    P5_SOURCE_DIVERGED = "P5_SOURCE_DIVERGED"

class VerdictStatus(StrEnum):
    CONFORMING = "conforming"
    DIVERGENT = "divergent"
    UNKNOWN = "unknown"        # honest "can't decide" — parse failure, bail-out; never a guess

class MetricSpec(BaseModel):
    name: str
    owner: str | None = None
    canonical_asset_name: str | None = None
    canonical_dbt_unique_id: str | None = None
    grain: str | None = None
    required_filter_concepts: tuple[str, ...] = ()
    source_assets: tuple[str, ...] = ()

class LineageInfo(BaseModel):
    direct_upstreams: tuple[str, ...] = ()
    leaf_sources: tuple[str, ...] = ()
    datahub_upstreams: tuple[str, ...] = ()

class MetricAsset(BaseModel):
    asset_id: str                 # stable key used everywhere
    name: str
    datahub_urn: str | None
    dbt_unique_id: str | None
    sql_path: str | None
    compiled_sql: str             # demo: dbt compiled; real-repo: manifest-resolved (§10)
    dialect: str
    lineage: LineageInfo
    meta: dict[str, Any] = {}

class PredicateFact(BaseModel):
    key: str                      # canonical normalized SQL text — equality basis for P1
    concept: str | None           # test_account | soft_delete | refund | status | bot | active_status
    clause: Literal["where", "join_on", "having", "aggregate_filter"]
    raw_sql: str

class JoinFact(BaseModel):
    key: str
    join_type: str
    left_ref: str | None
    right_ref: str | None
    condition_keys: tuple[str, ...]
    cardinality: Literal["many_to_one", "fanout_risk", "unknown"]   # from dbt unique tests (§6.2)
    raw_sql: str

class AggregateFact(BaseModel):
    key: str                      # e.g. "sum:distinct=false:expr=net_amount"
    function: str
    distinct: bool
    expression_key: str
    expression_raw_sql: str
    output_alias: str | None
    filter_predicates: tuple[PredicateFact, ...] = ()

class TimeFact(BaseModel):
    key: str
    timestamp_column: str
    grain: str | None             # day | week | month
    timezone: str | None
    boundary_predicates: tuple[PredicateFact, ...] = ()
    raw_sql: str

class SqlSemantics(BaseModel):    # the fingerprint
    asset: MetricAsset
    parse_ok: bool
    parse_error: str | None
    normalized_sql: str
    source_tables: tuple[str, ...]
    table_aliases: dict[str, str]
    joins: tuple[JoinFact, ...]
    filters: tuple[PredicateFact, ...]
    aggregates: tuple[AggregateFact, ...]
    time_dimensions: tuple[TimeFact, ...]
    group_by_keys: tuple[str, ...]
    select_aliases: tuple[str, ...]

class DiffFinding(BaseModel):
    finding_id: str
    pattern: Pattern
    reason_code: ReasonCode
    severity: Literal["high", "medium", "low"]
    confidence: Literal["proven", "heuristic"]      # heuristic = naming-based fanout etc.
    canonical_asset_id: str
    candidate_asset_id: str
    canonical_fragment: str | None                  # normalized SQL fragment shown side-by-side
    candidate_fragment: str | None
    canonical_lines: tuple[int, int] | None         # best-effort; None if unmatched
    candidate_lines: tuple[int, int] | None
    details: dict[str, Any]                         # includes "concept" for P1
    deterministic_summary: str                      # machine text, always present
    narration: str | None = None                    # LLM or template prose, filled by llm/

class AssetVerdict(BaseModel):
    asset: MetricAsset
    status: VerdictStatus
    findings: tuple[DiffFinding, ...]
    unknown_reason: str | None = None

class ExecutionSample(BaseModel):                   # carrier for seed-verified numbers (WP-12 cut)
    asset_id: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    delta_vs_canonical: str | None = None
    error: str | None = None

class DataHubWritebackResult(BaseModel):            # expected WP-03 amendment target
    attempted: bool
    glossary_term_urn: str | None
    canonical_tag_urn: str | None
    nonconforming_tag_urn: str | None
    updated_asset_urns: tuple[str, ...]
    errors: tuple[str, ...] = ()

class AgentResult(BaseModel):                       # expected WP-03b amendment target
    attempted: bool
    skipped_reason: str | None
    question: str | None
    command: tuple[str, ...]
    stdout: str
    stderr: str
    expected_mentions_hit: tuple[str, ...] = ()

class MetricVerdict(BaseModel):
    metric: MetricSpec
    canonical_asset: MetricAsset
    canonical_semantics: SqlSemantics
    asset_verdicts: tuple[AssetVerdict, ...]
    canonical_definition_markdown: str
    canonical_sql: str

class RunResult(BaseModel):                         # the one artifact every layer consumes
    run_id: str
    metric_verdict: MetricVerdict
    execution_samples: tuple[ExecutionSample, ...] = ()   # demo: filled from expected_numbers.yml
    datahub_writeback: DataHubWritebackResult | None = None
    analytics_agent: AgentResult | None = None
    llm_used: bool = False
    generated_at: datetime
```

Orchestration entry point:

```python
def run_metriccourt(
    metric_name: str, config_path: Path, manifest_path: Path, out_dir: Path,
    datahub_url: str | None = None, write_back: bool = False,
    analytics_agent: bool = False, no_llm: bool = False,
) -> RunResult: ...
```

CLI: `metriccourt run --metric revenue --config configs/metriccourt.demo.yml --manifest
demo/dbt/target/manifest.json [--datahub-url http://localhost:8080] [--write-back]
[--analytics-agent] [--no-llm] --out runs/revenue` — always writes `index.html` **and**
`run_result.json` (the inter-packet hand-off artifact and acceptance-test target). Also:
`metriccourt writeback --record run_result.json [--dry-run]` (idempotent; `--dry-run` prints the
aspect batch — doubles as the demo's "what will change" beat), `metriccourt report --record … --out …`,
`metriccourt scan-repo --config configs/real_repos.yml --repo gitlab --metric revenue --out …`.

---

## 5. Toy warehouse + dbt design (scope-cut)

### 5.1 Schemas

Postgres 16 in `demo/docker-compose.yml`. Three schemas: `raw` (seeds), `staging` (views),
`analytics` (marts). `generate_schema_name.sql` uses the custom schema name verbatim so DataHub URNs
stay predictable.

### 5.2 Seeds (hand-crafted trap rows)

**`raw.orders`** — `order_id, customer_id, created_at, paid_at, status, is_test_order, deleted_at,
gross_amount, net_amount, refunded_amount`:

| id | created (UTC) | paid (UTC) | status | test | deleted | gross | net | refund | purpose |
|---|---|---|---|---|---|---:|---:|---:|---|
| 1 | 2024-01-05 | 2024-01-05 | paid | f | – | 120 | 100 | 0 | canonical Jan (2 line items → P2 trap) |
| 2 | 2024-01-20 | 2024-01-20 | paid | f | – | 60 | 50 | 0 | canonical Jan |
| 3 | 2024-01-25 | 2024-01-26 | refunded | f | – | 80 | 70 | 70 | refund/status trap |
| 4 | 2024-01-29 | 2024-01-29 | paid | t | – | 1000 | 900 | 0 | test-account trap |
| 5 | 2024-01-31 23:30 | 2024-02-01 00:30 | paid | f | – | 40 | 35 | 0 | created-vs-paid month trap |
| 6 | 2024-02-10 | 2024-02-10 | cancelled | f | – | 90 | 80 | 0 | status trap |
| 7 | 2024-02-14 | 2024-02-14 | paid | f | 02-15 | 30 | 25 | 0 | soft-delete trap |
| 8 | 2024-02-20 | 2024-02-20 | paid | f | – | 200 | 180 | 0 | canonical Feb |

Canonical revenue: **Jan 150, Feb 215**. Every divergent model's headline number differs from its
canonical (asserted by tests; frozen in `demo/expected_numbers.yml`).

**`raw.order_items`** — order 1 has **two** line items → orders×items join double-counts (P2).
**`raw.payments`** — drifts slightly from orders (P5 source for revenue).
**`raw.users`** — active normals, a test user, a deleted user, an inactive user, a Jan-created/Feb-active user.
**`raw.sessions`** — two same-day sessions for one user (distinct trap), a bot session, a deleted
session, and a session at **2024-02-01 03:00 UTC** (= Jan 31 22:00 America/New_York — the P3 timezone
trap for `au_local`).
**`raw.pageviews`** — multiple pageviews per session → P2 fanout for active_users.
**`raw.user_activity_events`** — P5 source for active_users.

Canonical active_users daily counts are designed in WP-04 and frozen in `expected_numbers.yml`; the
constraint is invariant: every divergent model yields a distinct, hand-verifiable headline number.

### 5.3 dbt project

Seeds → `+schema: raw`; staging views → `+schema: staging`; marts → `+schema: analytics` (views).
`profiles.yml` reads `METRICCOURT_PG_*` env vars. `schema.yml` declares `unique` tests on every PK —
the P2 detector consumes these as grain declarations (metadata-driven, not name-driven). Divergent
models get **realistic, plausible business descriptions with no pattern hints** (fix #22); the planted
pattern lives only in `meta: {metriccourt: {metric, pattern, expected_reason_code}}` + tag
`planted_divergence` — **read by tests only, never by the analyzer**.

### 5.4 Mart SQL spec sheet (frozen; shared input of WP-04 and WP-05 — fix #5)

Committed as `demo/mart_spec.md` before either packet is dispatched. Canonicals:

- **revenue** — `fct_revenue`: `SUM(net_amount)` by `date_trunc('month', paid_at)`, `status='paid'`,
  `is_test_order=false`, `deleted_at is null`, `refunded_amount=0`, from `stg_orders`.
- **active_users** — `fct_active_users`: `COUNT(DISTINCT s.user_id)` by
  `date_trunc('day', s.started_at)` from `stg_sessions s JOIN stg_users u`, `is_bot=false`,
  `s.is_deleted=false`, `u.is_test_user=false`, `u.deleted_at is null`, `u.status='active'`
  (the canonical **contains a join** — proves conformance checking isn't "has no joins").

| metric | P1 | P2 | P3 | P4 | P5 |
|---|---|---|---|---|---|
| revenue | `rev_ops`: keeps refunded + test orders | `rev_items`: joins order_items, sums `o.net_amount` after fanout | `rev_growth`: `created_at` month | `rev_gross`: `SUM(gross_amount)` | `rev_pay`: built from `stg_payments` |
| active_users | `au_all`: no bot/test/deleted/status filters | `au_evt_join`: joins pageviews, counts after fanout | `au_local`: day in `America/New_York` (P3_TIMEZONE) | `au_rows`: `COUNT(s.session_id)` not distinct | `au_events`: built from `stg_user_activity_events` |

P3 sub-type coverage: revenue P3 = `P3_TIME_COLUMN`, active_users P3 = `P3_TIMEZONE`;
`P3_BOUNDARY` (`<` vs `<=`, BETWEEN inclusivity) is proven by unit fixtures in WP-07/WP-09, not a
planted model (scope cut).

### 5.5 Number verification split (fix #9)

duckdb and Postgres disagree exactly where the P3 traps live (`AT TIME ZONE`, tz session settings).
Therefore:

- `tests/unit/test_seed_numbers.py` (duckdb, runs in CI without Docker) re-implements and asserts
  **arithmetic-only** models: `fct_revenue`, `rev_ops`, `rev_items`, `rev_growth`, `rev_gross`,
  `rev_pay`, `au_all`, `au_evt_join`, `au_rows`, `au_events`, `fct_active_users` (UTC day grain is
  engine-stable) — marked `verified_by: duckdb` in `expected_numbers.yml`.
- `tests/integration/test_demo_dbt_build.py` (Postgres) asserts **every** number in
  `expected_numbers.yml`, including `au_local` — `verified_by: postgres`.
- WP-05 acceptance re-runs `test_seed_numbers.py` so a mart wording change that shifts a frozen
  number fails loudly (fix #5).

### 5.6 Ingestion

```bash
datahub docker quickstart          # image tag recorded in README; Apple Silicon: Docker RAM ≥ 10 GB (fix #11)
docker compose -f demo/docker-compose.yml up -d postgres
dbt --project-dir demo/dbt --profiles-dir demo/dbt seed && dbt ... build && dbt ... docs generate
datahub ingest -c demo/recipes/postgres.yml   # platform_instance: metriccourt  (fix #10)
datahub ingest -c demo/recipes/dbt.yml        # platform_instance: metriccourt, target_platform: postgres
```

**Sibling invariant (fix #10):** both recipes set the same `platform_instance` so dbt and Postgres
datasets sibling; `scripts/assert_datahub.sh` asserts via GraphQL that (a) a known URN exists and
(b) one dbt model node resolves to a siblinged dbt/postgres pair. Run in WP-01 (placeholder table)
and re-run in WP-05 (against `fct_revenue`). Without this, write-back lands on dbt URNs while the
agent reads postgres URNs and the before/after demo silently breaks.

---

## 6. SQLGlot diff algorithm

### 6.1 Normalization (`analysis/normalize.py`)

`def normalize(sql: str, dialect: str, schema: dict | None) -> NormalizedTree | BailOut`

1. `sqlglot.parse_one(sql, read=dialect)`; ParseError → verdict UNKNOWN with reason.
2. Inline CTEs (recursive substitution; bail on depth > 5 or recursive CTEs).
3. `qualify()` with a schema dict from the dbt manifest → resolves `SELECT *`, attaches a table to
   every column ref.
4. Canonical aliasing: fully-qualified source names; user aliases stripped (map preserved for
   fragment attribution).
5. Predicate canonicalization: `optimizer.normalize` (CNF) + `simplify` + constant folding; flatten
   AND trees; sort conjuncts and `IN` lists lexicographically; orient comparisons; expand `BETWEEN`;
   `NOT x` → `x = false`; lowercase unquoted identifiers.
6. Aggregate canonicalization → keys like `sum:distinct=false:expr=net_amount` (DISTINCT and
   `FILTER (WHERE …)` preserved).
7. Time canonicalization: detect `date_trunc`/`EXTRACT`/range predicates on timestamp columns;
   record (column, grain, tz-wrapper).
8. Fragment/line mapping (`fragments.py`): `expr.sql(dialect)` as `raw_sql`; best-effort
   substring/similarity match back to compiled SQL lines; `None` when unmatched (SQLGlot does not
   preserve source spans — stated in the report footer).
9. ORDER BY / LIMIT recorded but excluded from equivalence.

### 6.2 Extraction (`analysis/extract.py`)

`def extract_semantics(asset: MetricAsset, table_profiles: dict[str, TableProfile] | None) -> SqlSemantics`

One tree walk fills every field. Sources cross-checked against dbt `parents`; **manifest wins on
conflict** (sees through ephemeral models). Join cardinality: join key set covers a declared `unique`
test on the right relation → `many_to_one`; else `fanout_risk` (`confidence: heuristic` when only
naming heuristics — `_items`, `events`, `pageviews` — support it). `TableProfile` priority:
dbt tests → schema.yml meta → naming heuristics.

### 6.3 Comparison (`diff/engine.py`)

`def compare_asset_to_canonical(canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext) -> AssetVerdict`

Rules run **P5 → P2 → P1 → P3 → P4** (source/grain differences explain downstream noise; all firing
rules are reported; order affects fragment attribution). No findings → CONFORMING ("equivalent up to
normalization"). Any bail-out → UNKNOWN with reason. Never guess.

- **P5**: leaf-source sets from manifest lineage (recursive `depends_on.nodes`; fallback DataHub
  upstreams, then SQL refs). Primary-measure source differs or no leaf overlap → `P5_SOURCE_DIVERGED`.
- **P2**: `fanout_risk` join in candidate but not canonical, AND a vulnerable aggregate
  (`sum(one_side.col)`, `count(*)`, non-distinct count) above it without grain restoration →
  `P2_GRAIN_FANOUT`.
- **P1**: conjunct-set diff on canonical predicate keys → `P1_FILTER_MISSING` / `P1_FILTER_EXTRA`;
  each tagged with `classify_filter_concept` (test_account / soft_delete / refund / status / bot /
  active_status) in `details["concept"]`, checked against `MetricSpec.required_filter_concepts`.
- **P3**: `TimeFact` field-by-field → `P3_TIME_COLUMN`, `P3_TIMEZONE`, `P3_BOUNDARY` (grain diff
  reported under `P3_BOUNDARY` detail `grain_diff`).
- **P4**: primary aggregate = alias matching metric name, else first SELECT aggregate →
  `P4_AGG_FUNC` / `P4_AGG_ARG` / `P4_DISTINCTNESS`; aggregate `FILTER` diffs fold into `P4_AGG_ARG`.

### 6.4 Known limits (verbatim in README + report footer — honesty is a feature)

1. Five deterministic divergence classes only — no general SQL equivalence proof.
2. Syntactic-semantic equivalence only: `status != 'refunded'` vs `status IN ('paid','pending')`
   reports as a filter difference even if the data domain makes them equivalent.
3. Window functions, LATERAL, recursive CTEs, UNION-heavy models → UNKNOWN, never a guessed verdict.
4. Cardinality inference trusts dbt `unique` tests; absent tests → heuristic-confidence findings.
5. Real-repo mode is static AST only; findings are "definition divergence candidates," not claims of
   business incorrectness.
6. Fragment line highlighting is best-effort.
7. Jinja-heavy repos may have skipped files (counts reported); dialect transpilation can produce
   false negatives on exotic syntax.

---

## 7. DataHub integration

Two API surfaces carried into the WP-03 spike (Jul 18–19); adapter `datahub/client.py` is the only
surface the rest of the code sees; the winner is productionized in WP-13.

```python
class DataHubClient:
    def search_assets(self, query: str, env: str | None = None) -> list[DataHubAssetRef]: ...
    def get_upstream_urns(self, dataset_urn: str) -> tuple[str, ...]: ...
    def get_dataset_description(self, dataset_urn: str) -> str | None: ...
    def upsert_glossary_term(self, term_id: str, info: TermPayload) -> str: ...
    def attach_term(self, asset_urn: str, term_urn: str) -> None: ...
    def ensure_tag(self, tag_id: str, description: str) -> str: ...
    def add_tag(self, asset_urn: str, tag_urn: str) -> None: ...        # merges, never overwrites
    def upsert_doc_block(self, asset_urn: str, markdown: str) -> None: ...  # sentinel-delimited, idempotent
    def set_structured_properties(self, entity_urn: str, props: dict[str, str]) -> None: ...
```

**Option A** — SDK v2 (`datahub.sdk.DataHubClient`): `search.get_urns`, `lineage.get_lineage`,
`entities.get/update` with `.tags/.terms/.description/.structured_properties`.
**Option B** — classic graph + emitter: `DataHubGraph` (`get_urns_by_filter`, `get_aspect`,
`execute_graphql`) + `DatahubRestEmitter.emit_mcp(MetadataChangeProposalWrapper(...))` with
`schema_classes` aspects (`GlossaryTermInfoClass`, `GlobalTagsClass`,
`EditableDatasetPropertiesClass`, `StructuredPropertiesClass`, …).

**Write-back content (identical under either option):**

- **Tags**: `urn:li:tag:metric_canonical`, `urn:li:tag:metric_nonconforming`, per-reason
  `mc_p1_filter` … `mc_p5_source`. Attachment always merges with existing `GlobalTags`.
- **Glossary term**: `urn:li:glossaryTerm:MetricCourt.<metric>`. Definition = canonical-definition
  markdown (canonical SQL, owner, grain, required filters, source assets — **always carried here
  regardless of the structured-props outcome**) + `customProperties: {metriccourt_run_id,
  metriccourt_metric}`.
- **Structured properties**: `metriccourt.canonical_sql/.owner/.grain/.required_filters/.source_assets`
  (lists as JSON strings if arrays unsupported). Target = glossary term if the pinned OSS version
  supports it, else the canonical **dataset** (WP-03 decides; **optional for the gate** — fix #12).
- **Docs on divergent assets**: sentinel-delimited idempotent block
  (`<!-- metriccourt:start metric=<m> -->` … `<!-- metriccourt:end -->`) with verdict, reason codes,
  canonical-vs-asset SQL fragments, glossary-term link. First line: "NON-CONFORMING for <metric>
  reporting — use <canonical asset> (see glossary term)" — LLMs weight leading text (feeds §8).
- All write-back idempotent and re-runnable; `writeback --dry-run` prints the batch.

---

## 8. Analytics Agent loop

Package: `pip install datahub-analytics-agent` (PyPI 0.3.4, Apache-2.0). `analytics-agent
quickstart` serves http://localhost:8100; config under `~/.datahub/analytics-agent/`; subcommands
`start|stop|status|logs|config`. **WP-03b (gate input C, Jul 18–19) executes this for real** — pip
install, quickstart wizard against local OSS DataHub + toy Postgres, one question, config keys
recorded in `spikes/agent_smoke.md` (fix #3). If 0.3.x cannot ground against local OSS quickstart,
the loop-closer beat is replaced at the gate by the pre-committed alternative: before/after shown via
DataHub UI + report + `writeback --dry-run` narration (recorded in the gate memo; C failure
downgrades the demo beat, it does not fail the gate).

Wrapper `src/metriccourt/analytics_agent.py`:

```python
def run_analytics_agent_question(question: str, datahub_url: str, postgres_uri: str,
                                 out_dir: Path, no_llm: bool) -> AgentResult: ...
```

`no_llm=True` → deterministic skip artifact; missing env → skip unless `--analytics-agent-required`.

**Demo protocol** (scripted in `scripts/e2e_demo.sh` up to the browser beats):
(1) configure agent once; (2) **before shot** — "What was total revenue in January and February
2024?" against a catalog of 6 conflicting revenue models; capture answer + context-quality score;
(3) `metriccourt run --metric revenue --write-back`; (4) **after shot** — re-ask; expected:
`fct_revenue` selected, glossary term cited, higher context score, **150 / 215**; (5) coda — on-screen
numbers match the seed-verified evidence row in the report.

**Citation check is mechanical (fix #21):** case-insensitive substring match of `MetricCourt.revenue`
or the term URN in agent stdout → recorded in `AgentResult.expected_mentions_hit`;
`demo/questions.yml` holds one question per metric with `expected_mentions` (`fct_revenue`, `150`,
`215`, term name). WP-14 measures the 5-run success rate in July (target ≥4/5), with mitigations
(leading-text docs, deprecation-style tags, fixed LLM+temperature, backup framing = context-score
jump + cited term) applied and re-measured on miss.

---

## 9. HTML report

Single self-contained HTML: inline CSS (from `court.css` at render time), no JS beyond `<details>`,
zero external requests — works from `file://` and from `examples/` on GitHub. Courtroom aesthetic:
parchment background, ink headings, exhibit boxes, red/green/amber status seals, monospace SQL,
yellow-highlighted divergent fragments; light/dark via `prefers-color-scheme`.

Sections: (1) Masthead — "MetricCourt — In re: *revenue*", docket line (run id, timestamp, mode,
LLM on/off, DataHub URL, manifest path); (2) Verdict summary — conforming/divergent/unknown + P1-P5
counts; (3) The Ruling — canonical card mirroring exactly what went to DataHub; (4) Per-asset verdict
cards — status badge, URNs, reason-code chips, deterministic summary, narration, evidence panel with
side-by-side *normalized* fragments (original SQL collapsed underneath, best-effort highlight);
(5) Exhibit table — assets × reason-codes matrix (the Devpost screenshot); (6) **Seed-verified
evidence** — each asset's headline number vs canonical + delta %, sourced from
`expected_numbers.yml` and labeled "verified against the seeded warehouse in CI, not re-executed at
render time" (WP-12 cut, fix #1); (7) DataHub write-back receipt; (8) Analytics Agent loop —
question, answer, expected-mentions hit, context score before/after; (9) Real-repo coda (when
present); (10) Known-limits footer — §6.4 verbatim + tool versions + repo link.

Renderer: `report/html.py: render_html_report(run_result, out_dir) -> Path` +
`write_run_result_json(...)`. Golden snapshot test with `generated_at` frozen. Committed samples in
`examples/`.

---

## 10. Real-repo static scan

`metriccourt scan-repo --config configs/real_repos.yml --repo gitlab --metric revenue --out
runs/gitlab-revenue` — static AST only (no `execution/` exists to import).

**Manifest acquisition (fix #17 — confirmed during Jul 20–26, WP-10, before demo content is bet on
it):** per repo, in order: (1) published CI artifacts / public dbt docs `manifest.json` (GitLab
publishes dbt docs — confirm and download); (2) `dbt parse` locally with stub `profiles.yml`
(requires `dbt deps` + compatible dbt-core — attempt and record outcome). The **executed** method +
repo SHA + manifest snapshot are pinned in `realworld/repos.lock.md`. A repo whose manifest cannot be
acquired by Jul 26 is demoted to stretch (Mattermost is first in line for demotion — it publishes no
manifest artifact).

`sources/dbt_manifest.py` then does manifest-driven ref resolution: replace `{{ ref() }}`/
`{{ source() }}` with resolved relation names, render trivial jinja via
`realrepo/jinja_preprocess.py`, mark unrenderable models UNKNOWN — counted honestly.

**Targets:** `gitlab-data/analytics` (Snowflake, priority), `mattermost/mattermost-data-warehouse`
(Snowflake, demote-first), `dbt-labs/jaffle-shop` (smoke). Clustering (`realrepo/cluster.py`):
name/description regex on metric tokens + shared terminal sources → clusters; medoid representative;
pairwise P1-P5 after `sqlglot.transpile(read="snowflake", write="postgres")`.

**Reporting discipline:** only high-confidence findings (parse OK, same metric alias, clear reason
code, fragments available); fixed wording: *"Static AST finding: these assets appear to compute
similarly named metrics with different definitions. This is not a claim that either definition is
wrong."* No survivor → honest "attempted" coda. **Acceptance is executable (fix #19):**
`findings.json` schema-valid, `summary.parsed_files > 50` (gitlab), UNKNOWN-rate reported; an
un-planted divergence is a stretch goal, not acceptance. Manual triage deadline Aug 4.

---

## 11. Work-packet table

Difficulty tags: **fugu** = mechanical/volume (Sakana Fugu) · **gpt** = subtle logic (GPT-5.5) ·
**claude** = integration/judgment (Claude agents with tool access). Dual-tagged packets are counted
by their drafting tag. Full standalone prompts: `PACKETS.md`.

| WP | Name | Tag | Deps | Window | Deliverable (one line) | Acceptance (one line) |
|---|---|---|---|---|---|---|
| 01 | env-up | claude | — | Jul 18–19 | Compose + quickstart + both recipes (matching `platform_instance`) + `assert_datahub.sh` | Executable: quickstart green, health curl 200, GraphQL URN found, versions + Docker RAM pinned in README |
| 02 | core-domain | gpt | — | Jul 18–19 | `domain.py` (§4) + `config.py` + minimal `ci.yml` + import-linter + Makefile | Round-trip serialization test green; CI + `lint-imports` pass on push |
| 03 | writepath-spike | claude | 01 | Jul 18–19 | Spike both API options + both structured-props targets; decision memo; pin `acryl-datahub` | **Gate input A** checklist (§13.1) all green; memo answers option + target |
| 03b | agent-smoke | claude | 01 | Jul 18–19 | Install `datahub-analytics-agent`, quickstart, 1 grounded question, config keys → `spikes/agent_smoke.md` | **Gate input C** (§13.3): grounded answer OR documented failure + fallback beat chosen |
| 04 | seed-data | fugu | mart_spec | Jul 20–26 | 7 seed CSVs per trap spec + `expected_numbers.yml` (with `verified_by`) + duckdb test (arithmetic-only) | `pytest tests/unit/test_seed_numbers.py` green, no Docker; every divergent ≠ canonical |
| 05 | dbt-models | fugu | 01, 04, mart_spec | Jul 20–26 | Full dbt project: 7 staging + 12 marts + schema.yml (unique tests, meta blocks, realistic descriptions) + frozen manifest & compiled-SQL fixtures | `dbt build` green; Postgres test asserts ALL numbers; `test_seed_numbers.py` re-run green; sibling check green |
| 06 | manifest-loader | fugu | 02, 05 | Jul 20–26 | `sources/dbt_manifest.py` (`load_assets`, ref resolution, lineage) | Toy manifest fixture → 12 correct `MetricAsset`s; gitlab snippet loads; bad jinja → flag, not raise |
| 07 | normalize | gpt | 02 | Jul 20–26 | `analysis/normalize.py` + `fragments.py` per §6.1; sqlglot pinned | 12 equivalence pairs byte-identical; 6 bail-outs return reasons |
| 08 | extract | gpt | 05, 06, 07 | Jul 20–26 | `analysis/extract.py` + `semantics.py`; 12 golden fingerprints from committed compiled-SQL fixtures | Each toy model's `SqlSemantics` matches its golden (offline) |
| 09 | rules+diff | gpt | 08 | Jul 20–26 | `diff/` engine + 5 rule modules + per-rule tests + golden engine test | **Gate input B** (§13.2): ≥1/family, ≥8/10 models, zero false codes on canonicals |
| 10 | real-scan-smoke | claude | 06, 07 | Jul 20–26 | Manifest acquisition confirmed+pinned per repo; normalize-only smoke over gitlab SQL | `repos.lock.md` has executed method+SHA per repo; %parse-fail + top-3 crash classes committed |
| 11 | cli+orchestrator | fugu | 02, 06–09 | Jul 27–31 | typer CLI + `orchestrator.py` + `util/` | Offline `--no-llm` run exits 0; `run_result.json` validates against `RunResult` |
| ~~12~~ | ~~execution~~ | — | — | — | **CUT (fix #1).** Report uses seed-verified numbers from `expected_numbers.yml`; live execution = post-Aug-5 stretch only | — |
| 13 | writeback | gpt→claude | 03, 11 | Jul 27–31 | Productionize spike winner into `datahub/{client,urns,writeback}.py` | Write-back twice → second run no-op; re-read verifies term/tags/docs/props |
| 14 | agent-loop | claude | 03b, 13 | Jul 27–31 | `analytics_agent.py` + 5× before/after protocol + `docs/agent_loop.md` + `questions.yml` | ≥4/5 after-runs select `fct_revenue` AND term substring in stdout (fix #21); `--no-llm` skip artifact |
| 15 | narrate | fugu | 02, 09 | Jul 27–31 | `llm/` client + narrator + deterministic templates for every ReasonCode | `--no-llm` narration non-empty for all codes; mock-LLM path falls back on timeout |
| 16 | report | fugu→claude | 11, 15 | Aug 1–7 | `report/` per §9 + committed `examples/revenue_verdict/` + snapshot test | Snapshot green (`generated_at` frozen); zero external URLs; opens from `file://` |
| 17 | real-repos | claude | 10, 16 | Aug 1–7 | Full-engine sweep over pinned repos; findings + `examples/real_gitlab.html`; triage by Aug 4 | `findings.json` schema-valid, `parsed_files > 50`, UNKNOWN-rate stated (fix #19); divergence = stretch |
| 18 | e2e+ci | claude | 11, 13–16 | Aug 1–7 | `e2e_demo.sh` (<10 min, idempotent) + full CI + README quickstart | Fresh-clone run in clean container / cloud-agent empty-home session, README-only (fix #20) |
| 19 | rehearsal | claude | 14, 17, 18 | Aug 1–5 | `docs/demo_script.md` (<3 min beats) + 2 recorded rehearsals + before/after stills | Runtime <3:00; every claim traceable to a committed artifact |
| 19b | video-rough-cut | claude | 19 | Aug 5–6 | Rough cut of final video (narration recorded, beats assembled) by **Aug 6** (fix #15) | Rough cut watchable end-to-end; asset list for final edit complete |
| 20a | devpost-draft | claude | — | **Aug 1** | Draft Devpost entry created; every required field enumerated in `docs/devpost_checklist.md` (fix #16) | Checklist includes hosted-video (YouTube/Vimeo public URL), screenshots, built-with, testing instructions |
| 20 | submission | claude | 19b, 20a | Aug 8–9 | Final video (edit-and-upload only) + README + Devpost submitted **Aug 9** | Judging-criteria checklist done; all links tested in incognito |
| 21 | oss-bonus | claude | 13, 20 | Aug 9–10 (stretch) | `metric-reconcile` Skill PR upstream + MetricDefinition RFC | PR + RFC links live, referenced from Devpost. Skills-repo name verified first (unverified as of Jul 17) |

**Counts:** 22 committed packets (fugu 6, gpt 5, claude 11) + 1 stretch (WP-21, claude); WP-12 cut.

**Critical path:** WP-01/WP-04 → WP-05 → WP-08 → WP-09 → **Jul 26 gate** (domain freeze) → WP-11 →
WP-13 → WP-14 → WP-19 → WP-19b → WP-20.

---

## 12. Execution protocol (draft → integrate → judge loop)

The build runs as a three-role loop. `PACKETS.md` holds one ready-to-send prompt per packet.

### 12.1 Draft (external LLMs)

Packets tagged **fugu** (mechanical/volume → Sakana Fugu) or **gpt** (subtle logic → GPT-5.5) are
sent verbatim from `PACKETS.md`. Every external packet ships with the standing bundle:
(1) the current `src/metriccourt/domain.py`, (2) the packet prompt (interfaces already inlined),
(3) any files listed under *Inputs*, (4) the standing footer: *"Write complete files at the exact
paths given; do not invent new cross-module imports; do not touch files outside your Deliverables;
acceptance commands must pass as written; return every file in full (no diffs, no ellipses)."*
The external LLM returns complete files only — it never runs anything.

### 12.2 Integrate and test (Claude agents)

A Claude agent with tool access applies each draft on branch `wp-XX`, then runs, in order: the
packet's acceptance commands exactly as written → `pytest tests/unit` → `lint-imports` → linters.
Claude-tagged packets (docker, DataHub, browser, video work) are executed directly by Claude agents
end-to-end — same branch and acceptance discipline, no external draft step.

### 12.3 Judge

- **Green** → merge to main, tick the calendar, update the packet log.
- **Red, trivial** (≤30 min fix: import path, fixture path, off-by-one) → Claude fixes in place,
  notes the fix in the integrating PR.
- **Red, substantive** → **bounce**: the failure transcript + minimal repro is appended to the packet
  prompt and re-sent to the same external LLM. **Max 2 bounces per packet**; after the second
  failure, Claude rewrites the packet by hand and the packet log records the re-tag (this is
  schedule signal — three re-tags in a week triggers a scope-drop from §1's droppables list).

### 12.4 Standing rules

- **domain.py drift:** draft-stable after WP-02; amendments only via a claude-owned PR updating all
  dependents (expected only from WP-03/WP-03b findings); hard-frozen at the Jul 26 gate (fix #8).
  Post-freeze changes require touching every dependent in one PR and a note in the gate doc.
- **Goldens (fix #24):** regenerate only via `make regen-goldens`; regenerated diffs are reviewed
  line-by-line in the integrating PR — never rubber-stamped.
- **Pinning:** `constraints.txt` frozen the day WP-03 passes; no `pip install -U` after Jul 26;
  version-sensitive code quarantined in `datahub/urns.py`, `datahub/client.py`, `analytics_agent.py`.
- **Parallelism:** WP-04+WP-07 need no repo state and dispatch the moment build week 1 opens;
  WP-05 dispatches as soon as WP-04's CSVs land; WP-06/08/09 chain behind their declared deps —
  dependency edges in §11 are the truth, not the calendar rows.

---

## 13. Pivot gate — Sunday Jul 26 evening

Recorded in `docs/pivot_gate_2026-07-26.md`, which is written (including the fallback paragraph)
**before** the gate is evaluated.

### 13.1 Gate input A — write path (from WP-03; executable checklist, fix #12)

PASS requires **all** of:
- [ ] Glossary term created with markdown definition; re-read matches the write.
- [ ] Tag ensured + attached to a dataset; re-read shows *merged* `GlobalTags` (pre-existing tags intact).
- [ ] Sentinel doc block written; re-read matches; second write is a byte-identical no-op.
- [ ] Term attached to an ingested dataset; re-read confirms.

Structured properties: attempted on **both** targets (glossary term, dataset); outcome recorded in
the memo; **explicitly NOT required to pass** — the fallback (payload in term markdown + props on the
canonical dataset if either target works) ships regardless.

### 13.2 Gate input B — diff engine (from WP-09; thresholds, fix #13)

PASS = all of:
- [ ] ≥1 correct detection in **every** pattern family P1–P5 across the 10 divergent toy models.
- [ ] ≥8/10 divergent models detected with the correct pattern family.
- [ ] **Zero** false P-codes on canonical-vs-canonical comparisons.
- [ ] Bail-out fixtures produce UNKNOWN with reasons (never a guessed verdict).

A single flaky heuristic no longer pivots an otherwise-working product; misses are logged as known
gaps in the report footer.

### 13.3 Gate input C — agent loop (from WP-03b; recorded Jul 19, confirmed at gate)

Outcome recorded, not pass/fail for the gate: **grounded** (agent answered from the toy catalog) →
demo keeps the agent beat; **not grounded** (needs Cloud, version-incompatible, wizard-only blocker)
→ demo beat switches to the pre-committed alternative (DataHub UI before/after + `writeback
--dry-run` narration). A C failure downgrades the demo, it does not trigger the pivot.

### 13.4 Decision + slip rule + pre-committed fallback (fixes #2, #14)

- **PASS** (A and B green) → proceed to build week 2.
- **Slip rule:** if A or B is not evaluable on Jul 26, maximum 48 h extension; not green by
  **Tue Jul 28 evening → automatic pivot**, no relitigation.
- **Pre-committed fallback (written into the gate doc before the gate):** *MetricCourt Registry* —
  a glossary-only canonical-metric registry: hand-declared canonical definitions (SQL, owner, grain,
  required filters) written to DataHub as glossary terms + tags + sentinel docs via the proven WP-03
  write path, with the same courtroom report rendering declared-vs-actual asset inventory (no diff
  engine), and the same agent before/after beat. Reuses WP-01–05, 11, 13, 14, 16 nearly unchanged;
  drops WP-07–09 outputs to "best-effort annotations". This is a smaller but complete, demoable
  product — the gate is a real fork, not "continue vs nothing".

---

## 14. Top 5 remaining risks

1. **DataHub write-path drift (API surface + structured-props target).** Unproven until WP-03 runs.
   *Contained by:* day-1 spike of both options and both targets, adapter isolation, fallback ships
   regardless, executable gate checklist, version pinning at spike-pass. *Residual:* if OSS
   quickstart 1.6 breaks glossary/tag round-trips entirely, the Jul 28 auto-pivot fires.
2. **Analytics Agent groundability + nondeterminism.** WP-03b moves the "can it ground on local OSS
   at all" discovery to day 1-2, and WP-14 measures 5-run success in July — but the after-shot
   remains probabilistic at demo time. *Residual:* demo may need the fallback framing
   (context-score jump + cited term) or pre-recorded stills.
3. **Solo part-time schedule compression.** Even post-cut (12 models, WP-12 gone, WP-10 shrunk),
   11 claude-tagged packets + ops + video ≈ 30–34 h against ~34–40 h available — thin slack.
   *Contained by:* ordered droppables list, bounce-count-as-signal rule, Sunday gate + 48 h slip
   rule, video rough cut pulled to Aug 6. *Residual:* one bad integration week consumes the buffer.
4. **SQLGlot brittleness on real-world SQL.** Now threatens only the coda (WP-17), not the core demo
   (dialect-controlled compiled SQL): UNKNOWN is first-class, WP-10 smoke surfaces parser gaps and
   manifest-acquisition failures by Jul 26, per-repo demotion is pre-agreed.
5. **Version drift across the stack** (quickstart image, acryl-datahub, analytics-agent 0.3.x,
   sqlglot). *Contained by:* everything pinned at spike-pass, no upgrades after Jul 26,
   version-sensitive code quarantined, DataHub search treated as authoritative for URNs.
   *Locked-decision flags:* `datahub-analytics-agent` verified real (0.3.4); the skills upstream
   repo name for WP-21 is still unverified — confirm before opening the PR; structured-props-on-term
   is resolved by WP-03, fallback ships either way.
