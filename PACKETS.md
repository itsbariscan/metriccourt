# MetricCourt — Work Packets (standalone prompts)

One section per packet. Each **Prompt** block is ready to send as-is: all interface context is
inlined, so the packet needs no other file to be understood. Attachment lists name what physically
ships alongside the prompt (the prompt is authoritative even without them).

Dispatch map: **fugu** → Sakana Fugu (mechanical/volume) · **gpt** → GPT-5.5 (subtle logic) ·
**claude** → Claude agent with tool access (integration/judgment). Dual-tagged packets are drafted
by the first tag and integrated/polished by the second.

Judge loop (applies to every external packet): a Claude agent applies the returned files on branch
`wp-XX`, runs the acceptance commands exactly as written, then `pytest tests/unit` + `lint-imports`.
Green → merge. Red-trivial (≤30 min) → Claude fixes in place. Red-substantive → failure transcript
appended to this prompt and re-sent; max 2 bounces, then Claude rewrites by hand.

Shared context paragraph referenced as **[CTX]** below — prepend it verbatim to every prompt:

> MetricCourt is an open-source tool that reconciles metric definitions in a dbt + DataHub stack:
> it parses dbt models' SQL with SQLGlot, diffs each candidate model against a canonical metric
> definition across five deterministic divergence patterns (P1 filter, P2 join-grain, P3 time-window,
> P4 aggregation, P5 source-table), writes verdicts back to DataHub (glossary term, tags, docs,
> structured properties), and renders a self-contained courtroom-styled HTML verdict report.
> Stack: Python >= 3.11, pydantic v2 (frozen models), typer CLI, Jinja2, sqlglot (pinned).
> Demo warehouse: Postgres 16, dbt, 2 metrics (revenue, active_users) x 5 planted divergence
> patterns = 12 mart models. Verdicts are CONFORMING / DIVERGENT / UNKNOWN — UNKNOWN is an honest
> "can't decide", never a guess.

Standing footer referenced as **[FOOTER]** — append it verbatim to every external (fugu/gpt) prompt:

> Standing rules: Write complete files at the exact paths given. Do not invent cross-module imports
> beyond those listed. Do not modify or create any file not listed under Deliverables. Acceptance
> commands must pass as written. Return every file in full — no diffs, no ellipses, no TODO
> placeholders. You cannot run anything; write code you are confident passes.

---

## WP-01 `env-up` — claude — deps: none — Jul 18–19

**Prompt (Claude agent, tool access):**

[CTX]

You are setting up the demo environment on macOS (Apple Silicon). Deliver and verify:

1. `demo/docker-compose.yml` — `postgres:16` service, env from `.env.example`
   (`METRICCOURT_PG_HOST/PORT/USER/PASSWORD/DB`), persistent volume, healthcheck.
2. `scripts/setup_datahub.sh` — runs `datahub docker quickstart`; before running, check Docker
   Desktop memory and warn if < 10 GB (quickstart + postgres + agent need ~8–12 GB on Apple Silicon).
3. `demo/recipes/postgres.yml` — ingest schemas `raw`, `staging`, `analytics`;
   **`platform_instance: metriccourt`**, `env: DEV`.
4. `demo/recipes/dbt.yml` — `manifest_path`/`catalog_path` under `demo/dbt/target/`,
   `target_platform: postgres`, **`platform_instance: metriccourt`** (must match the postgres recipe
   exactly — this is what makes dbt and postgres datasets sibling; the write-back → agent loop
   silently breaks without it), `env: DEV`.
5. `scripts/demo_up.sh` — compose up → wait for pg healthy → `dbt seed && dbt build && dbt docs
   generate` (project/profiles dir `demo/dbt`) → `datahub ingest -c` both recipes → print banner
   with URLs. Idempotent.
6. `scripts/assert_datahub.sh` — executable assertions, no UI steps:
   (a) GMS health endpoint curl returns 200 (discover the correct endpoint for the pinned
   quickstart version and hard-code it with a comment);
   (b) `assert_urn_exists <urn>` — GraphQL search via curl, exit non-zero if missing;
   (c) `assert_sibling_pair <dbt_node_name>` — GraphQL query proving the dbt node and its postgres
   dataset are siblinged. (b)/(c) are re-used by WP-05.
7. `.env.example` — every env var the project reads, values blanked.

Because the dbt project does not exist yet (WP-05), create a throwaway table
`analytics.placeholder_check` in postgres, ingest, and run `assert_urn_exists` against it; the
sibling check is validated for syntax now and exercised for real in WP-05.

Acceptance (all executable):
- `datahub docker quickstart` completes; `scripts/assert_datahub.sh health` exits 0.
- `docker compose -f demo/docker-compose.yml up -d` → pg healthy.
- `datahub ingest -c demo/recipes/postgres.yml` succeeds; `assert_urn_exists` finds the placeholder
  dataset URN.
- README section "Environment" records: quickstart image tag, `acryl-datahub` version, `datahub`
  CLI `--version` output, Docker Desktop RAM setting used, the health endpoint used.

---

## WP-02 `core-domain` — gpt — deps: none — Jul 18–19

**Attachments:** none (this packet creates the interface everyone else receives).

**Prompt:**

[CTX]

You are writing the single source of truth for all cross-layer types, plus the minimal CI that
enforces layering from day 2. After merge this file is draft-stable (changes only via owner PR) and
hard-freezes on Jul 26.

Deliverables:

1. `src/metriccourt/domain.py` — pydantic v2, every model `model_config = ConfigDict(frozen=True)`,
   `from __future__ import annotations`, stdlib `StrEnum`. Implement EXACTLY these types (field
   names, types, defaults as written; add docstrings freely):

```python
class Pattern(StrEnum):
    P1_FILTER = "P1_filter_difference"
    P2_JOIN_GRAIN = "P2_join_grain_difference"
    P3_TIME_WINDOW = "P3_time_window_difference"
    P4_AGGREGATION = "P4_aggregation_difference"
    P5_SOURCE_TABLE = "P5_source_table_difference"

class ReasonCode(StrEnum):
    P1_FILTER_MISSING = "P1_FILTER_MISSING"; P1_FILTER_EXTRA = "P1_FILTER_EXTRA"
    P2_GRAIN_FANOUT = "P2_GRAIN_FANOUT"
    P3_TIME_COLUMN = "P3_TIME_COLUMN"; P3_TIMEZONE = "P3_TIMEZONE"; P3_BOUNDARY = "P3_BOUNDARY"
    P4_AGG_FUNC = "P4_AGG_FUNC"; P4_AGG_ARG = "P4_AGG_ARG"; P4_DISTINCTNESS = "P4_DISTINCTNESS"
    P5_SOURCE_DIVERGED = "P5_SOURCE_DIVERGED"
    # one enum member per line in the real file

class VerdictStatus(StrEnum):
    CONFORMING = "conforming"; DIVERGENT = "divergent"; UNKNOWN = "unknown"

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
    asset_id: str
    name: str
    datahub_urn: str | None
    dbt_unique_id: str | None
    sql_path: str | None
    compiled_sql: str
    dialect: str
    lineage: LineageInfo
    meta: dict[str, Any] = {}

class PredicateFact(BaseModel):
    key: str                      # canonical normalized SQL text — equality basis for P1
    concept: str | None           # test_account|soft_delete|refund|status|bot|active_status
    clause: Literal["where", "join_on", "having", "aggregate_filter"]
    raw_sql: str

class JoinFact(BaseModel):
    key: str
    join_type: str
    left_ref: str | None
    right_ref: str | None
    condition_keys: tuple[str, ...]
    cardinality: Literal["many_to_one", "fanout_risk", "unknown"]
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
    grain: str | None             # day|week|month
    timezone: str | None
    boundary_predicates: tuple[PredicateFact, ...] = ()
    raw_sql: str

class SqlSemantics(BaseModel):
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
    confidence: Literal["proven", "heuristic"]
    canonical_asset_id: str
    candidate_asset_id: str
    canonical_fragment: str | None
    candidate_fragment: str | None
    canonical_lines: tuple[int, int] | None
    candidate_lines: tuple[int, int] | None
    details: dict[str, Any]
    deterministic_summary: str
    narration: str | None = None

class AssetVerdict(BaseModel):
    asset: MetricAsset
    status: VerdictStatus
    findings: tuple[DiffFinding, ...]
    unknown_reason: str | None = None

class ExecutionSample(BaseModel):
    asset_id: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    delta_vs_canonical: str | None = None
    error: str | None = None

class DataHubWritebackResult(BaseModel):
    attempted: bool
    glossary_term_urn: str | None
    canonical_tag_urn: str | None
    nonconforming_tag_urn: str | None
    updated_asset_urns: tuple[str, ...]
    errors: tuple[str, ...] = ()

class AgentResult(BaseModel):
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

class RunResult(BaseModel):
    run_id: str
    metric_verdict: MetricVerdict
    execution_samples: tuple[ExecutionSample, ...] = ()
    datahub_writeback: DataHubWritebackResult | None = None
    analytics_agent: AgentResult | None = None
    llm_used: bool = False
    generated_at: datetime
```

2. `src/metriccourt/config.py` — pydantic-settings `MetricCourtSettings` reading env
   (`METRICCOURT_PG_*`, `DATAHUB_GMS_URL`, `DATAHUB_TOKEN`, `OPENAI_API_KEY/BASE_URL/MODEL`,
   `METRICCOURT_NO_LLM`).
3. `.importlinter` — layers contract: `metriccourt.analysis` and `metriccourt.diff` may import only
   `metriccourt.domain` (plus sqlglot); `metriccourt.datahub`, `metriccourt.report`,
   `metriccourt.llm` may import `metriccourt.domain` and never each other; only
   `metriccourt.orchestrator` and `metriccourt.cli` import across layers.
4. `.github/workflows/ci.yml` — on push: install `-e .[dev]`, run `pytest tests/unit` and
   `lint-imports`.
5. `Makefile` — targets `test`, `lint`, `regen-goldens` (placeholder that later packets extend).
6. `pyproject.toml` — hatchling, `requires-python = ">=3.11"`, extras `[datahub] [dbt] [llm]
   [report] [dev]` (dev: pytest, duckdb, import-linter, ruff).
7. `tests/unit/test_domain_serialization.py` — build a fully-populated `RunResult` by hand,
   `model_dump_json` → `model_validate_json`, assert equality; assert every enum serializes to its
   string value; assert models are frozen (mutation raises).

Acceptance: `pytest tests/unit/test_domain_serialization.py` green; `lint-imports` exits 0.

[FOOTER]

---

## WP-03 `writepath-spike` — claude — deps: WP-01 — Jul 18–19 — **GATE INPUT A**

**Prompt (Claude agent, tool access):**

[CTX]

Throwaway spike deciding the DataHub write path. Two candidate API surfaces, both shipped
primitives: **Option A** = SDK v2 (`from datahub.sdk import DataHubClient`; `search.get_urns`,
`lineage.get_lineage`, `entities.get/update` with `.tags/.terms/.description/
.structured_properties`). **Option B** = classic (`DataHubGraph` for reads/GraphQL +
`DatahubRestEmitter.emit_mcp(MetadataChangeProposalWrapper(...))` with `schema_classes` aspects:
`GlossaryTermInfoClass`, `GlobalTagsClass`/`TagAssociationClass`,
`EditableDatasetPropertiesClass`, `StructuredPropertiesClass`).

Write `spikes/writeback_spike.py` exercising BOTH options against the WP-01 quickstart instance:
1. Create glossary term `urn:li:glossaryTerm:MetricCourt.spike` with a markdown definition.
2. Ensure tag `urn:li:tag:metric_nonconforming` + attach to an ingested dataset — attachment must
   MERGE with existing GlobalTags, never overwrite.
3. Write a sentinel-delimited doc block (`<!-- metriccourt:start metric=spike -->` …
   `<!-- metriccourt:end -->`) on a dataset; write it twice; second write must be a no-op.
4. Attach the term to a dataset.
5. Attempt structured properties (`metriccourt.canonical_sql` etc.) on BOTH targets: the glossary
   term AND a dataset. Record which target(s) work in OSS quickstart.
6. **Re-read every written aspect and print it** — a write without a verified read does not count.

Then write the decision memo `src/metriccourt/datahub/README.md`: which option won and why; where
structured props live (term / dataset / neither); exact class+method names to productionize; pin
`acryl-datahub` into `constraints.txt`.

Acceptance = **gate input A executable checklist** (all must pass; structured props explicitly
optional): term round-trips; tag attaches with merge semantics verified; sentinel doc block
round-trips and second write is a no-op; term-to-dataset attach round-trips. Script exits 0 and
prints PASS/FAIL per checklist line. If findings require changes to `DataHubWritebackResult` in
`domain.py`, open the owner PR now — the freeze lands Jul 26.

---

## WP-03b `agent-smoke` — claude — deps: WP-01 — Jul 18–19 — **GATE INPUT C**

**Prompt (Claude agent, tool access):**

[CTX]

1–2 h smoke deciding whether the Analytics Agent demo beat is viable on local OSS. The product's
signature moment is a before/after: the agent answers a revenue question badly against a messy
catalog, then correctly after MetricCourt write-back. If `datahub-analytics-agent` 0.3.x cannot
ground against local OSS quickstart at all, we must know NOW, not after the pivot window.

Steps:
1. `pip install datahub-analytics-agent` (record exact version).
2. `analytics-agent quickstart` → complete the wizard (provider/model/API key from
   `~/Documents/cred.md` env names; never print values). Service expected at :8100.
3. Inspect `~/.datahub/analytics-agent/` — record every config key relevant to the DataHub
   connection and the Postgres warehouse connection.
4. Point it at the WP-01 local DataHub (GMS :8080) + toy Postgres; ask one question about the
   ingested placeholder/catalog content.
5. Record: did the answer show grounding in the DataHub catalog (context-quality score, cited
   assets)? `analytics-agent status|logs` output on failure.

Write findings to `spikes/agent_smoke.md`: version, config keys, grounded yes/no, evidence,
blockers (Cloud-token requirement? server-version incompatibility? wizard-only config?).

Acceptance (**gate input C** — recorded outcome, not pass/fail): either a grounded answer is
demonstrated, or the failure is documented with the fallback demo beat explicitly chosen
(DataHub UI before/after + `writeback --dry-run` narration). If `AgentResult` in `domain.py` needs
fields changed, open the owner PR before the Jul 26 freeze.

---

## WP-04 `seed-data` — fugu — deps: mart spec (inlined) — Jul 20–26

**Attachments:** `demo/mart_spec.md` (identical to the spec inlined below).

**Prompt:**

[CTX]

You are building the demo seed data: hand-crafted trap rows where every planted divergence produces
a distinct, hand-verifiable headline number. No random generation, no volume.

**Frozen mart spec (source of truth — WP-05 builds the SQL from this same sheet):**

Canonical **revenue** (`fct_revenue`): `SUM(net_amount)` by `date_trunc('month', paid_at)` where
`status='paid' AND is_test_order=false AND deleted_at IS NULL AND refunded_amount=0`, from orders.
Canonical **active_users** (`fct_active_users`): `COUNT(DISTINCT s.user_id)` by
`date_trunc('day', s.started_at)` from sessions s JOIN users u ON s.user_id=u.user_id where
`s.is_bot=false AND s.is_deleted=false AND u.is_test_user=false AND u.deleted_at IS NULL AND
u.status='active'`.

Divergent variants (10): revenue — `rev_ops` (keeps refunded+test orders), `rev_items` (joins
order_items, sums `o.net_amount` after fanout), `rev_growth` (`created_at` month), `rev_gross`
(`SUM(gross_amount)`), `rev_pay` (from payments); active_users — `au_all` (no bot/test/deleted/
status filters), `au_evt_join` (joins pageviews, counts after fanout), `au_local` (day in
`America/New_York`), `au_rows` (`COUNT(s.session_id)`, not distinct), `au_events` (from
user_activity_events).

Deliverables:

1. Seed CSVs under `demo/dbt/seeds/`:
   - `orders.csv` — columns `order_id,customer_id,created_at,paid_at,status,is_test_order,
     deleted_at,gross_amount,net_amount,refunded_amount`; EXACTLY these 8 rows (timestamps UTC,
     dates at 00:00 unless shown):
     1: created 2024-01-05, paid 2024-01-05, paid, test=f, deleted=null, 120/100/0
     2: 2024-01-20, 2024-01-20, paid, f, null, 60/50/0
     3: 2024-01-25, 2024-01-26, refunded, f, null, 80/70/70
     4: 2024-01-29, 2024-01-29, paid, t, null, 1000/900/0
     5: 2024-01-31 23:30, 2024-02-01 00:30, paid, f, null, 40/35/0
     6: 2024-02-10, 2024-02-10, cancelled, f, null, 90/80/0
     7: 2024-02-14, 2024-02-14, paid, f, deleted 2024-02-15, 30/25/0
     8: 2024-02-20, 2024-02-20, paid, f, null, 200/180/0
     → canonical revenue MUST be Jan 150 / Feb 215.
   - `order_items.csv` — `line_item_id,order_id,product_id,quantity,unit_price,line_amount,
     net_line_amount,is_deleted`; order 1 has TWO line items (fanout trap); every other order one.
   - `payments.csv` — `payment_id,order_id,paid_at,payment_status,amount,refund_amount`; drifts
     from orders (at least one amount and one status differ) so `rev_pay` diverges.
   - `users.csv` — `user_id,created_at,last_seen_at,email,is_test_user,deleted_at,status`; include:
     ≥3 active normal users, 1 test user, 1 deleted user, 1 status='inactive' user, 1 user created
     Jan but active Feb.
   - `sessions.csv` — `session_id,user_id,started_at,is_bot,is_deleted`; include: two same-day
     sessions for one user (distinct trap), one bot session, one deleted session, one session at
     exactly `2024-02-01 03:00:00` UTC (= Jan 31 22:00 America/New_York — the timezone trap: its
     UTC day and NY day differ).
   - `pageviews.csv` — `pageview_id,session_id,user_id,viewed_at,url`; ≥2 pageviews for at least
     two sessions (fanout trap for `au_evt_join`).
   - `user_activity_events.csv` — `event_id,user_id,event_at,event_name,is_test_event`; user set
     deliberately differing from the sessions-derived actives so `au_events` diverges.
2. `demo/expected_numbers.yml` — for ALL 12 models: the headline numbers (revenue models: Jan+Feb
   totals; active_users models: per-day counts), each entry with `verified_by: duckdb` or
   `verified_by: postgres`. `au_local` (and any tz-sensitive number) is `verified_by: postgres`.
   Hard constraint: every divergent model's numbers differ from its canonical's.
3. `tests/unit/test_seed_numbers.py` — duckdb in-memory: load the CSVs, re-implement each
   **arithmetic-only** model per the spec above (all except `au_local`), assert every
   `verified_by: duckdb` number, and assert each divergent number != its canonical. No Postgres, no
   Docker, no network.

Acceptance: `pytest tests/unit/test_seed_numbers.py` green; canonical revenue Jan 150 / Feb 215.

[FOOTER]

---

## WP-05 `dbt-models` — fugu — deps: WP-01, WP-04, mart spec — Jul 20–26

**Attachments:** `demo/mart_spec.md` (same sheet as WP-04), WP-04's seed CSVs +
`expected_numbers.yml`.

**Prompt:**

[CTX]

You are writing the complete demo dbt project against the frozen mart spec (inlined in WP-04's
prompt; identical sheet attached). Seeds already exist. Model FILE NAMES must be realistic business
names — the planted pattern must never leak into a name, description, or comment.

Deliverables:

1. `demo/dbt/dbt_project.yml` — seeds → `+schema: raw`; `models/staging` → `+schema: staging`,
   materialized view; `models/marts` → `+schema: analytics`, view.
2. `demo/dbt/profiles.yml` — postgres from `METRICCOURT_PG_*` env vars.
3. `demo/dbt/macros/generate_schema_name.sql` — use the custom schema name verbatim (no target
   prefixing) so URNs stay predictable.
4. `demo/dbt/models/sources.yml` — the 7 raw tables as sources.
5. 7 staging views `demo/dbt/models/staging/stg_{orders,order_items,payments,users,sessions,
   pageviews,user_activity_events}.sql` + `schema.yml` — light rename/cast only, no filters.
6. 12 mart models per the frozen spec:
   `marts/revenue/{fct_revenue,rev_ops,rev_items,rev_growth,rev_gross,rev_pay}.sql`,
   `marts/active_users/{fct_active_users,au_all,au_evt_join,au_local,au_rows,au_events}.sql`.
   `au_local` uses `(s.started_at AT TIME ZONE 'America/New_York')::date` day grain.
7. `schema.yml` per mart directory:
   - `unique` tests on every PK of staging models referenced (orders.order_id,
     order_items.line_item_id, sessions.session_id, users.user_id, …) — the P2 detector reads these
     as grain declarations;
   - **realistic, plausible business descriptions on every model** (e.g. "Operational revenue view
     used by the ops dashboard") with ZERO hints about planted patterns;
   - on each divergent model: `meta: {metriccourt: {metric: <m>, pattern: <P*_..._difference>,
     expected_reason_code: <CODE>}}` + tag `planted_divergence`; canonicals: tag `canonical_metric`.
     These meta blocks are read by TESTS ONLY, never by the analyzer.
   Expected reason codes: rev_ops→P1_FILTER_MISSING, rev_items→P2_GRAIN_FANOUT,
   rev_growth→P3_TIME_COLUMN, rev_gross→P4_AGG_ARG, rev_pay→P5_SOURCE_DIVERGED,
   au_all→P1_FILTER_MISSING, au_evt_join→P2_GRAIN_FANOUT, au_local→P3_TIMEZONE,
   au_rows→P4_DISTINCTNESS, au_events→P5_SOURCE_DIVERGED.
8. `demo/expected_findings.yml` — map every model → expected pattern + reason code list (mirror of
   the meta blocks, consumed by the diff-engine gate test).
9. `tests/integration/test_demo_dbt_build.py` (marked `@pytest.mark.integration`) — query every
   mart in Postgres and assert EVERY number in `demo/expected_numbers.yml`, including
   `verified_by: postgres` entries (`au_local`).

Integration steps run by the integrating Claude agent (you just write the files):
`dbt build` green; `pytest -m integration tests/integration/test_demo_dbt_build.py` green;
`pytest tests/unit/test_seed_numbers.py` re-run green (if a mart wording change shifted a frozen
number, STOP and reconcile with WP-04 — do not edit expected_numbers.yml unilaterally);
`scripts/assert_datahub.sh assert_sibling_pair fct_revenue` green after ingestion; copy
`demo/dbt/target/manifest.json` → `tests/fixtures/manifests/toy_manifest.json` and each mart's
compiled SQL → `tests/fixtures/sql/compiled/<model>.sql` (frozen fixtures for WP-06/WP-08).

[FOOTER]

---

## WP-06 `manifest-loader` — fugu — deps: WP-02, WP-05 — Jul 20–26

**Attachments:** `domain.py`, `tests/fixtures/manifests/toy_manifest.json`,
`tests/fixtures/manifests/gitlab_snippet.json`.

**Prompt:**

[CTX]

You are writing the dbt-manifest loader. Interfaces you consume (already in
`src/metriccourt/domain.py` — import, do not redefine):

```python
class LineageInfo(BaseModel):
    direct_upstreams: tuple[str, ...] = ()
    leaf_sources: tuple[str, ...] = ()      # recursive to source/seed leaves
    datahub_upstreams: tuple[str, ...] = ()

class MetricAsset(BaseModel):
    asset_id: str          # use dbt unique_id
    name: str
    datahub_urn: str | None    # None at load time; filled later by datahub layer
    dbt_unique_id: str | None
    sql_path: str | None
    compiled_sql: str          # "" when unrenderable (see below)
    dialect: str
    lineage: LineageInfo
    meta: dict[str, Any] = {}  # carries manifest node meta verbatim + flags
```

Deliverables:

1. `src/metriccourt/sources/dbt_manifest.py`:
   - `load_assets(manifest_path: Path, dialect: str) -> list[MetricAsset]` — one asset per model
     node. SQL preference: `compiled_code`/`compiled_sql` if present, else resolve `raw_code`:
     replace `{{ ref('x') }}` / `{{ source('a','b') }}` with the manifest's resolved relation names
     (`nodes[*].relation_name` / `sources[*].relation_name`), render trivial jinja
     (`{{ config(...) }}` → strip; `{{ var('v') }}` → project default from manifest metadata vars);
     anything still containing `{%` or `{{` after that → `compiled_sql=""` and
     `meta["metriccourt_unrenderable"]=True`. Never raise on a single bad node.
   - Lineage from `parent_map`: `direct_upstreams` = direct parents; `leaf_sources` = recursive
     walk to `source.`/`seed.` leaves.
   - `build_schema_dict(manifest_path: Path) -> dict` — {relation_name: {column: dtype}} from
     manifest columns, for sqlglot `qualify()` (consumed by WP-07/WP-08).
2. `tests/unit/test_dbt_manifest.py` — against the two committed fixtures.

Acceptance: `pytest tests/unit/test_dbt_manifest.py` green — toy fixture → exactly 12 mart
`MetricAsset`s (plus staging if included — marts filterable by fqn/path) with correct
`leaf_sources`; gitlab snippet loads without raising; a node with unrenderable jinja yields
`compiled_sql=""` + flag, not an exception.

[FOOTER]

---

## WP-07 `normalize` — gpt — deps: WP-02 — Jul 20–26

**Attachments:** `domain.py`.

**Prompt:**

[CTX]

You are writing the SQL normalization pipeline — the foundation the whole diff engine stands on.
Pure module: imports only `metriccourt.domain` + `sqlglot` (+stdlib). Pin the sqlglot version you
target in a comment at module top and in your reply.

Deliverables:

1. `src/metriccourt/analysis/normalize.py`:

```python
@dataclass(frozen=True)
class BailOut:
    reason: str            # human-readable: "recursive CTE", "window function", ...

@dataclass(frozen=True)
class NormalizedTree:
    expression: sqlglot.Expression     # fully normalized
    alias_map: dict[str, str]          # original alias -> fully-qualified name
    normalized_sql: str                # expression.sql(dialect, pretty=True) — deterministic

def normalize(sql: str, dialect: str, schema: dict | None) -> NormalizedTree | BailOut: ...
```

Pipeline (exact order):
1. `sqlglot.parse_one(sql, read=dialect)`; ParseError → `BailOut(reason=...)`.
2. Inline CTEs by recursive substitution; depth > 5 or recursive CTE → BailOut.
3. `sqlglot.optimizer.qualify.qualify(...)` with the provided schema dict → resolve `SELECT *`,
   attach a table to every column ref; qualify failure → BailOut.
4. Canonical aliasing: rewrite relation aliases to fully-qualified source names; preserve the
   original alias map for fragment attribution.
5. Predicate canonicalization: `optimizer.normalize` (CNF) + `optimizer.simplify` + constant fold;
   flatten AND trees; sort conjuncts and `IN` list members lexicographically by canonical text;
   orient comparisons literal-last (`false = is_test` → `is_test = false`); expand `BETWEEN` →
   `>= AND <=`; rewrite `NOT boolcol` → `boolcol = false`; lowercase unquoted identifiers.
6. Detect-and-BailOut: window functions, LATERAL, recursive constructs, UNION/EXCEPT/INTERSECT at
   top level (each with its own reason string).
7. ORDER BY / LIMIT: record on the tree's metadata, strip from the equivalence-relevant form.

2. `src/metriccourt/analysis/fragments.py`:
```python
def match_fragment_lines(fragment_sql: str, original_sql: str) -> tuple[int, int] | None
```
best-effort substring/similarity match of a normalized fragment back to the original compiled SQL;
`None` when no confident match (sqlglot does not preserve source spans — that is expected).

3. `tests/fixtures/sql/` — 12 equivalence pairs (same query written two ways: alias games,
   BETWEEN vs >=/<=, IN-list order, NOT vs = false, CTE vs inlined subquery, SELECT * vs explicit,
   commuted AND, quoted vs unquoted identifiers, oriented comparisons, mixed case, redundant
   parens, constant-folded arithmetic) + 6 bail-out cases (recursive CTE, window fn, LATERAL,
   UNION, depth>5 CTE chain, unparseable syntax).

4. `tests/unit/test_sql_normalize.py` — each pair normalizes to **byte-identical**
   `normalized_sql`; each bail-out returns `BailOut` with a non-empty reason; plus
   `match_fragment_lines` happy-path and no-match cases.

Acceptance: `pytest tests/unit/test_sql_normalize.py` green.

[FOOTER]

---

## WP-08 `extract` — gpt — deps: WP-05, WP-06, WP-07 — Jul 20–26

**Attachments:** `domain.py`, `analysis/normalize.py`, `analysis/fragments.py`,
`sources/dbt_manifest.py`, `tests/fixtures/sql/compiled/*.sql` (12 frozen compiled toy models),
`tests/fixtures/manifests/toy_manifest.json`.

**Prompt:**

[CTX]

You are turning normalized SQL into the semantic fingerprint (`SqlSemantics`). Pure module:
`metriccourt.domain` + `sqlglot` only. The fact types you must fill (already in `domain.py`;
shown in WP-02's prompt — key fields): `PredicateFact(key, concept, clause, raw_sql)`,
`JoinFact(key, join_type, left_ref, right_ref, condition_keys, cardinality, raw_sql)`,
`AggregateFact(key, function, distinct, expression_key, expression_raw_sql, output_alias,
filter_predicates)`, `TimeFact(key, timestamp_column, grain, timezone, boundary_predicates,
raw_sql)`, and the container `SqlSemantics(asset, parse_ok, parse_error, normalized_sql,
source_tables, table_aliases, joins, filters, aggregates, time_dimensions, group_by_keys,
select_aliases)`.

Deliverables:

1. `src/metriccourt/analysis/semantics.py`:
```python
@dataclass(frozen=True)
class TableProfile:
    relation: str
    unique_keys: tuple[tuple[str, ...], ...]   # from dbt unique tests
    source: Literal["dbt_tests", "schema_meta", "naming_heuristic"]

def classify_filter_concept(predicate_key: str) -> str | None
    # -> test_account | soft_delete | refund | status | bot | active_status | None
    # keyword/column-name based: is_test*, deleted_at/is_deleted, refund*, status, is_bot, active
```
2. `src/metriccourt/analysis/extract.py`:
```python
def extract_semantics(asset: MetricAsset,
                      table_profiles: dict[str, TableProfile] | None) -> SqlSemantics
```
   - Calls `normalize()`; BailOut → `SqlSemantics(parse_ok=False, parse_error=reason, ...)` with
     empty facts.
   - One tree walk fills: source tables (cross-check `asset.lineage`; manifest wins on conflict);
     filters as `PredicateFact` per conjunct with `concept=classify_filter_concept(key)` and the
     right `clause`; joins as `JoinFact` — `cardinality="many_to_one"` iff the join key set covers
     a `unique_keys` entry of the right relation's `TableProfile`, else `"fanout_risk"` when
     naming heuristics (`_items`, `events`, `pageviews`, plural detail tables) suggest fanout, else
     `"unknown"`; aggregates as `AggregateFact` with `key="{fn}:distinct={bool}:expr={normalized}"`
     including `FILTER (WHERE ...)` predicates; time dimensions as `TimeFact` from
     `date_trunc`/`EXTRACT`/range predicates on timestamp columns, recording tz wrapper
     (`AT TIME ZONE 'x'` / `timezone('x', col)` / None); group-by keys and select aliases.
3. `tests/fixtures/semantics/<model>.json` — golden `SqlSemantics` (model_dump_json, sorted keys,
   indented) for all 12 toy models, generated from the attached compiled-SQL fixtures + the toy
   manifest's schema dict — fully offline-reproducible.
4. `tests/unit/test_semantics_extract.py` — regenerate each fingerprint from fixtures, compare to
   golden; assert specifically: `rev_items`/`au_evt_join`/`ord`-style joins carry
   `fanout_risk`-or-better cardinality from dbt unique tests; canonical `fct_active_users` join is
   `many_to_one`; `au_local` TimeFact has `timezone="America/New_York"`; `rev_growth` TimeFact
   column is `created_at`; filter concepts on `fct_revenue` = {status, test_account, soft_delete,
   refund}.
5. Extend `Makefile` `regen-goldens` to rebuild `tests/fixtures/semantics/` from the compiled
   fixtures.

Acceptance: `pytest tests/unit/test_semantics_extract.py` green, offline.

[FOOTER]

---

## WP-09 `rules+diff` — gpt — deps: WP-08 — Jul 20–26 — **GATE INPUT B**

**Attachments:** `domain.py`, `analysis/` modules, golden semantics fixtures,
`demo/expected_findings.yml`.

**Prompt:**

[CTX]

You are writing the deterministic diff engine — the pivot-gate test of the whole product. Pure
module: `metriccourt.domain` (+stdlib) only; inputs are `SqlSemantics` pairs. Output types (in
`domain.py`): `DiffFinding(finding_id, pattern, reason_code, severity, confidence,
canonical_asset_id, candidate_asset_id, canonical_fragment, candidate_fragment, canonical_lines,
candidate_lines, details, deterministic_summary, narration=None)` and `AssetVerdict(asset, status,
findings, unknown_reason)`. Reason codes: P1_FILTER_MISSING, P1_FILTER_EXTRA, P2_GRAIN_FANOUT,
P3_TIME_COLUMN, P3_TIMEZONE, P3_BOUNDARY, P4_AGG_FUNC, P4_AGG_ARG, P4_DISTINCTNESS,
P5_SOURCE_DIVERGED.

Deliverables:

1. `src/metriccourt/diff/engine.py`:
```python
class DiffContext(BaseModel):
    metric: MetricSpec
    table_profiles: dict[str, TableProfile]
    required_filter_concepts: tuple[str, ...]

def compare_asset_to_canonical(canonical: SqlSemantics, candidate: SqlSemantics,
                               context: DiffContext) -> AssetVerdict
```
Rules run in FIXED order **P5 → P2 → P1 → P3 → P4**; all firing rules are reported (order affects
fragment attribution only). Candidate `parse_ok=False` → status UNKNOWN with `unknown_reason`.
No findings → CONFORMING. Never guess.

2. Rule modules, each `def check(canonical, candidate, context) -> list[DiffFinding]`:
   - `p5_sources.py` — compare leaf-source sets (candidate's `asset.lineage.leaf_sources`,
     fallback `datahub_upstreams`, fallback `source_tables`). Primary-measure source differs or
     zero leaf overlap → P5_SOURCE_DIVERGED (details: both sets). Additional detail table with the
     same primary source → leave to P2.
   - `p2_join_grain.py` — a `fanout_risk` join in candidate but not canonical AND a vulnerable
     aggregate above it (`sum(one_side.col)`, `count(*)`, non-distinct count) without grain
     restoration (pre-aggregated subquery, `count(distinct base_pk)`, group-by base PK) →
     P2_GRAIN_FANOUT. `confidence="proven"` when cardinality came from dbt unique tests,
     `"heuristic"` when naming-based.
   - `p1_filters.py` — conjunct-set diff on `PredicateFact.key`s: canonical-only → P1_FILTER_MISSING
     (severity high if its `concept` ∈ `context.required_filter_concepts`), candidate-only →
     P1_FILTER_EXTRA; `details["concept"]` always set.
   - `p3_time_window.py` — align TimeFacts: column differs → P3_TIME_COLUMN; tz wrapper differs →
     P3_TIMEZONE; boundary inclusivity differs (`<` vs `<=`, BETWEEN) → P3_BOUNDARY; grain (day vs
     month) differs → P3_BOUNDARY with `details["grain_diff"]`.
   - `p4_aggregation.py` — primary aggregate = output_alias matching metric name, else first SELECT
     aggregate: function differs → P4_AGG_FUNC; normalized arg differs → P4_AGG_ARG; distinct flag
     differs → P4_DISTINCTNESS; aggregate-FILTER diffs fold into P4_AGG_ARG details.
   Every finding: deterministic `finding_id` (stable hash of rule+asset pair+key), both fragments
   (normalized SQL), best-effort line spans via `fragments.match_fragment_lines`, non-empty
   `deterministic_summary`.
3. `tests/unit/test_p1_filters.py` … `test_p5_sources.py` — hand-built `SqlSemantics` fixtures per
   rule, including the P3_BOUNDARY inclusivity case (no planted demo model covers it — unit
   fixtures are its only proof) and P2 grain-restoration negative cases.
4. `tests/unit/test_diff_engine_golden.py` — loads the 12 golden semantics fixtures +
   `demo/expected_findings.yml` and asserts the **gate thresholds**:
   (a) ≥1 correct detection in every pattern family P1–P5 across the 10 divergent models;
   (b) ≥8/10 divergent models detected with their expected pattern family;
   (c) ZERO findings on canonical-vs-itself and canonical-vs-other-metric-canonical;
   (d) bail-out fixtures → UNKNOWN with reason.
   Print a per-model scoreboard on failure.

Acceptance: `pytest tests/unit/ -k "p1 or p2 or p3 or p4 or p5 or diff_engine"` green — this IS
gate input B.

[FOOTER]

---

## WP-10 `real-scan-smoke` — claude — deps: WP-06, WP-07 — Jul 20–26

**Prompt (Claude agent, tool access):**

[CTX]

Rescoped early real-world smoke: normalize-only (the full diff engine is NOT required — do not wait
for WP-09). Two jobs, both must finish before the Jul 26 gate:

1. **Manifest acquisition, confirmed by execution** (not by reading docs), for each target repo:
   `gitlab-data/analytics` (priority), `mattermost/mattermost-data-warehouse`,
   `dbt-labs/jaffle-shop` (smoke). Per repo, in order: (a) find and DOWNLOAD a published
   `manifest.json` (GitLab publishes public dbt docs — locate the live URL); (b) else attempt
   `dbt deps && dbt parse` with a stub `profiles.yml` and a compatible dbt-core, recording every
   failure. Write `realworld/repos.lock.md`: per repo — url, pinned commit SHA, the acquisition
   method THAT ACTUALLY WORKED, manifest snapshot location, or "UNACQUIRABLE + why". A repo
   unacquirable by Jul 26 is demoted to stretch (Mattermost first in line). Commit a trimmed gitlab
   manifest snippet to `tests/fixtures/manifests/gitlab_snippet.json` if not already present.
2. **Normalize smoke**: run `load_assets` + `normalize()` (WP-06 + WP-07 only) over the acquired
   gitlab manifest's models. Produce `realworld/findings/gitlab_early.md`: models seen, %parse-ok,
   %bail-out by reason, %unrenderable-jinja, top-3 crash classes with one-line repro each. File
   issues for each crash class.

Acceptance: `repos.lock.md` committed with an executed acquisition method per repo (or explicit
UNACQUIRABLE); smoke report committed with %parse-ok > 0 on gitlab; no unhandled exception escapes
the runner (per-model try/except with an error taxonomy).

---

## WP-11 `cli+orchestrator` — fugu — deps: WP-02, WP-06–09 — Jul 27–31

**Attachments:** `domain.py`, signatures of `load_assets`, `extract_semantics`,
`compare_asset_to_canonical` (inlined below), `configs/metriccourt.demo.yml` shape.

**Prompt:**

[CTX]

You are writing the glue: typer CLI + orchestrator. These are the ONLY modules allowed to import
across layers. Functions you call (import, do not reimplement):

```python
# sources/dbt_manifest.py
def load_assets(manifest_path: Path, dialect: str) -> list[MetricAsset]
def build_schema_dict(manifest_path: Path) -> dict
# analysis/extract.py
def extract_semantics(asset: MetricAsset, table_profiles: dict[str, TableProfile] | None) -> SqlSemantics
# diff/engine.py
def compare_asset_to_canonical(canonical: SqlSemantics, candidate: SqlSemantics, context: DiffContext) -> AssetVerdict
# report/html.py  (may not exist yet — import inside the function, degrade gracefully)
def render_html_report(run_result: RunResult, out_dir: Path) -> Path
# llm/narrator.py (same)
def narrate_findings(run_result: RunResult, no_llm: bool) -> RunResult
```

Deliverables:

1. `src/metriccourt/orchestrator.py`:
```python
def run_metriccourt(metric_name: str, config_path: Path, manifest_path: Path, out_dir: Path,
                    datahub_url: str | None = None, write_back: bool = False,
                    analytics_agent: bool = False, no_llm: bool = False) -> RunResult
```
Flow: read config (metric specs: canonical unique_id, required_filter_concepts, candidate
selection by name/tag) → `load_assets` → build `TableProfile`s from the manifest's unique tests →
`extract_semantics` for canonical + candidates → `compare_asset_to_canonical` per candidate →
assemble `MetricVerdict` (canonical_definition_markdown generated from the spec + canonical SQL) →
fill `execution_samples` from `demo/expected_numbers.yml` when the file exists (label rows as
seed-verified; the live-execution layer is cut) → optional narrate/write-back/agent steps
(import lazily; on ImportError or disabled flag, leave the corresponding RunResult field None) →
ALWAYS write `out_dir/run_result.json` and, when the report module exists, `out_dir/index.html`.
2. `src/metriccourt/cli.py` — typer app `metriccourt`: `run` (flags exactly: `--metric --config
   --manifest --datahub-url --write-back --analytics-agent --no-llm --out`), `report --record
   run_result.json --out dir/`, `writeback --record run_result.json [--dry-run]`, `scan-repo
   --config --repo --metric --out`. Global `--no-llm`. Subcommands import their layer lazily so
   `run --no-llm` works with only analysis+diff installed.
3. `src/metriccourt/util/logging.py`, `util/paths.py` — run-id generation
   (`YYYYMMDD-HHMMSS-<metric>`), out-dir creation.
4. `configs/metriccourt.demo.yml` — revenue + active_users specs: canonical ids
   (`model.metriccourt_demo.fct_revenue`, `...fct_active_users`), required_filter_concepts
   (revenue: status, test_account, soft_delete, refund; active_users: bot, test_account,
   soft_delete, active_status), candidate model lists.

Acceptance: `metriccourt run --metric revenue --config configs/metriccourt.demo.yml --manifest
tests/fixtures/manifests/toy_manifest.json --no-llm --out /tmp/mc_rev` exits 0 **offline** (no
DataHub, no Postgres, no LLM) and `/tmp/mc_rev/run_result.json` passes
`RunResult.model_validate_json`; verdicts inside match expected_findings for revenue.

[FOOTER]

---

## WP-12 — CUT (do not dispatch)

The live-execution layer (`execution/`, psycopg evidence queries) is **cut per the schedule fix**.
The report's evidence section renders seed-verified numbers from `demo/expected_numbers.yml`
(already CI-verified against the seeded warehouse by WP-04/WP-05 tests), labeled honestly.
Revisit only if everything through WP-19 is green before Aug 5.

---

## WP-13 `writeback` — gpt draft, claude integrate — deps: WP-03, WP-11 — Jul 27–31

**Attachments:** `domain.py`, `src/metriccourt/datahub/README.md` (WP-03 decision memo — names the
winning API option, the structured-props target, and exact classes/methods), `spikes/writeback_spike.py`.

**Prompt (draft):**

[CTX]

Productionize the spiked DataHub write path. The attached decision memo is authoritative for which
API surface won (SDK v2 `datahub.sdk.DataHubClient` vs `DataHubGraph`+`DatahubRestEmitter`+
`MetadataChangeProposalWrapper`) and where structured properties attach (glossary term vs canonical
dataset vs skipped). Code to the memo; do not re-decide.

Deliverables:

1. `src/metriccourt/datahub/client.py` — the adapter, ONLY surface the rest of the code sees:
```python
class DataHubClient:
    def search_assets(self, query: str, env: str | None = None) -> list[DataHubAssetRef]: ...
    def get_upstream_urns(self, dataset_urn: str) -> tuple[str, ...]: ...
    def get_dataset_description(self, dataset_urn: str) -> str | None: ...
    def upsert_glossary_term(self, term_id: str, info: TermPayload) -> str: ...
    def attach_term(self, asset_urn: str, term_urn: str) -> None: ...
    def ensure_tag(self, tag_id: str, description: str) -> str: ...
    def add_tag(self, asset_urn: str, tag_urn: str) -> None: ...       # MERGE with existing, never overwrite
    def upsert_doc_block(self, asset_urn: str, markdown: str) -> None: ...  # sentinel-delimited, idempotent
    def set_structured_properties(self, entity_urn: str, props: dict[str, str]) -> None: ...
```
2. `src/metriccourt/datahub/urns.py` — ALL URN construction/mapping (dbt vs postgres platform,
   `platform_instance=metriccourt`, env DEV) quarantined here.
3. `src/metriccourt/datahub/writeback.py`:
```python
class DataHubWriteback:
    def ensure_structured_property_definitions(self) -> None: ...
    def write_verdict(self, verdict: MetricVerdict, run_id: str, dry_run: bool = False) -> DataHubWritebackResult
```
Content per verdict: tags `metric_canonical` / `metric_nonconforming` / per-reason `mc_p1_filter`…
`mc_p5_source`; glossary term `MetricCourt.<metric>` whose definition = canonical-definition
markdown (canonical SQL, owner, grain, required filters, source assets — always, regardless of
structured-props outcome) + customProperties `{metriccourt_run_id, metriccourt_metric}`; structured
props `metriccourt.canonical_sql/.owner/.grain/.required_filters/.source_assets` (lists as JSON
strings if needed) on the memo's target; sentinel doc block on every divergent asset
(`<!-- metriccourt:start metric=<m> -->` … `<!-- metriccourt:end -->`, replace-between semantics)
whose FIRST LINE is "NON-CONFORMING for <metric> reporting — use <canonical asset> (see glossary
term <urn>)". `dry_run=True` prints the full aspect batch and writes nothing. Everything
idempotent: second identical run produces zero aspect changes.
4. `src/metriccourt/datahub/graphql.py` — only if the memo says Option B: SearchDatasets +
   `scrollAcrossLineage(direction: UPSTREAM)` via `execute_graphql`.
5. `tests/integration/test_datahub_writeback.py` (`-m integration`) — against live quickstart:
   write verdict twice → second run reports no changes; re-read term/tags/doc block/props and
   assert equality; doc block survives a pre-existing description (sentinel replace only).

Acceptance (run by integrating Claude agent): `pytest -m integration
tests/integration/test_datahub_writeback.py` green; `metriccourt writeback --record
runs/rev/run_result.json --dry-run` prints a readable batch; UI screenshot checklist attached to PR.

[FOOTER]

---

## WP-14 `agent-loop` — claude — deps: WP-03b, WP-13 — Jul 27–31

**Prompt (Claude agent, tool access):**

[CTX]

Close the loop: prove the Analytics Agent picks the canonical model after write-back. Inputs:
`spikes/agent_smoke.md` (config keys, grounding verdict from WP-03b). If WP-03b concluded "not
grounded", implement only the wrapper + skip paths and execute the pre-committed fallback beat
(DataHub UI before/after + `writeback --dry-run`) — do not burn hours forcing the agent.

Deliverables:

1. `src/metriccourt/analytics_agent.py`:
```python
def run_analytics_agent_question(question: str, datahub_url: str, postgres_uri: str,
                                 out_dir: Path, no_llm: bool) -> AgentResult
```
subprocess wrapper around the `analytics-agent` CLI (0.3.x; quickstart/start/stop/status/logs/
config; :8100). `no_llm=True` → `AgentResult(attempted=False, skipped_reason="--no-llm")` +
deterministic artifact file; missing env → skip unless required. Capture stdout/stderr fully.
2. `demo/questions.yml` — one question per metric with `expected_mentions`; revenue: "What was
   total revenue in January and February 2024?" → expected_mentions: `fct_revenue`, `150`, `215`,
   `MetricCourt.revenue`. Mention-check = **case-insensitive substring over stdout**, results into
   `AgentResult.expected_mentions_hit`.
3. Execute the before/after protocol **5 times**: before-shot (no write-back) → `metriccourt run
   --metric revenue --write-back` → after-shot. Record per run: model cited, term cited (substring
   check), context-quality score before/after, numbers.
4. `docs/agent_loop.md` — success table, config keys used, wording/tag tuning applied
   (leading-text docs, deprecation-style tags, fixed LLM + temperature), decision on demo framing.

Acceptance: ≥4/5 after-runs select `fct_revenue` AND hit the term substring — else apply
mitigations, re-measure once, and record the fallback framing decision (context-score jump + cited
term, or WP-03b fallback beat). `--no-llm` path emits the deterministic skip artifact.

---

## WP-15 `narrate` — fugu — deps: WP-02, WP-09 — Jul 27–31

**Attachments:** `domain.py`.

**Prompt:**

[CTX]

You are writing the narration layer. HARD RULE: this layer never decides anything — findings arrive
fully decided (`DiffFinding.reason_code`, `deterministic_summary`, `details`); you only add prose
into `DiffFinding.narration` / set `RunResult.llm_used`. Relevant types: `DiffFinding` (fields:
reason_code, severity, details incl. `concept`, canonical_fragment, candidate_fragment,
deterministic_summary, narration), `ReasonCode` (P1_FILTER_MISSING, P1_FILTER_EXTRA,
P2_GRAIN_FANOUT, P3_TIME_COLUMN, P3_TIMEZONE, P3_BOUNDARY, P4_AGG_FUNC, P4_AGG_ARG,
P4_DISTINCTNESS, P5_SOURCE_DIVERGED), `RunResult`.

Deliverables:

1. `src/metriccourt/llm/client.py` — OpenAI-compatible chat client; `base_url`/`model`/`api_key`
   from env (`OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_API_KEY`); timeout + single retry; any
   error → raise `NarrationUnavailable`.
2. `src/metriccourt/llm/templates.py` — `def template_narration(finding: DiffFinding) -> str` —
   deterministic, non-empty courtroom-toned prose for EVERY ReasonCode member (exhaustive match;
   adding an enum member must break a test), interpolating details (concept, fragments, deltas).
3. `src/metriccourt/llm/prompts.py` — system + per-finding user prompt: narrate the decided
   finding in ≤3 sentences, forbid new claims/numbers not present in the finding.
4. `src/metriccourt/llm/narrator.py` —
   `def narrate_findings(run_result: RunResult, no_llm: bool) -> RunResult`: `no_llm=True` →
   templates only, `llm_used=False`; else try LLM per finding, fall back to template on
   `NarrationUnavailable` (never crash a run); returns a NEW RunResult (models are frozen —
   rebuild via `model_copy(update=...)`/reconstruction).
5. `tests/unit/test_no_llm.py` — every ReasonCode gets non-empty template narration; enum
   exhaustiveness; mock OpenAI-compatible server (local httpserver fixture): happy path fills
   narration and sets `llm_used=True`; timeout path falls back to templates without raising.

Acceptance: `pytest tests/unit/test_no_llm.py` green, offline.

[FOOTER]

---

## WP-16 `report` — fugu draft, claude polish — deps: WP-11, WP-15 — Aug 1–7

**Attachments:** `domain.py`, a real `runs/rev/run_result.json` from WP-11,
`demo/expected_numbers.yml`.

**Prompt (draft):**

[CTX]

You are writing the verdict report renderer. Input: a `RunResult` (see attached JSON; top-level:
`run_id`, `metric_verdict{metric, canonical_asset, canonical_semantics, asset_verdicts[],
canonical_definition_markdown, canonical_sql}`, `execution_samples[]` (seed-verified numbers),
`datahub_writeback`, `analytics_agent`, `llm_used`, `generated_at`). Output: ONE self-contained
HTML file — inline all CSS at render time from `assets/court.css`, no JS beyond native `<details>`,
ZERO external requests (no CDN, no fonts, no images by URL) — must work from `file://`.

Courtroom aesthetic: parchment background, ink headings, exhibit boxes, red/green/amber verdict
seals (DIVERGENT/CONFORMING/UNKNOWN), monospace SQL, yellow-highlighted divergent fragments;
light/dark via `prefers-color-scheme`.

Deliverables:

1. `src/metriccourt/report/html.py` —
   `def render_html_report(run_result: RunResult, out_dir: Path) -> Path` (writes `index.html`) +
   `def write_run_result_json(run_result: RunResult, out_dir: Path) -> Path`.
2. `src/metriccourt/report/templates/verdict.html.j2` — sections in order:
   (1) Masthead "MetricCourt — In re: *<metric>*" + docket line (run id, timestamp, mode, LLM
   on/off, DataHub URL, manifest path); (2) Verdict summary (conforming/divergent/unknown counts +
   per-pattern counts); (3) The Ruling — canonical card: asset, pretty canonical SQL, grain,
   required filters, owner, source assets, glossary-term URN if written; (4) Per-asset verdict
   cards — seal, URN + dbt id, reason-code chips, deterministic summary, narration, evidence panel:
   side-by-side normalized fragments with the differing part highlighted, original SQL in
   `<details>` with best-effort substring highlight; (5) Exhibit table — assets × reason-codes
   matrix; (6) Seed-verified evidence — per asset headline number vs canonical + delta %, from
   `execution_samples`, captioned "verified against the seeded warehouse in CI, not re-executed at
   render time"; (7) DataHub write-back receipt; (8) Analytics Agent loop (question, answer,
   expected-mentions hit, context scores) — omit section when None; (9) Real-repo coda when
   present; (10) Known-limits footer (verbatim limits text passed in via context) + tool versions +
   repo link.
3. `src/metriccourt/report/assets/court.css`.
4. `tests/unit/test_report_render.py` — golden snapshot with `generated_at` frozen; assert
   `re.search(r'src=\"http|href=\"http(?!s?://github.com/)', html)` finds no external asset
   references; assert every `AssetVerdict` appears; UNKNOWN assets render their `unknown_reason`.

Acceptance: `pytest tests/unit/test_report_render.py` green. Claude polish pass: open from
`file://`, both color schemes, commit `examples/revenue_verdict/{index.html,run_result.json}`,
run Lighthouse a11y once (target ≥90, recorded in PR).

[FOOTER]

---

## WP-17 `real-repos` — claude — deps: WP-10, WP-16 — Aug 1–7 (triage by Aug 4)

**Prompt (Claude agent, tool access):**

[CTX]

Full-engine static sweep over the repos pinned in `realworld/repos.lock.md` (only those with an
executed acquisition method; demoted repos are skipped). Build the missing `realrepo/` pieces as
needed: `scanner.py` (walk manifest → load_assets → extract → cluster → pairwise diff),
`jinja_preprocess.py` (conservative trivial-jinja rendering; unrenderable → UNKNOWN, counted),
`cluster.py` (metric-token regex on name/description/alias — revenue|mrr|arr|active_users|dau|mau —
+ shared terminal sources → clusters; medoid representative; pairwise P1–P5 after
`sqlglot.transpile(read="snowflake", write="postgres")`).

Rules: static AST only (`execution` does not exist); emit only high-confidence findings (parse OK,
same metric alias, clear reason code, fragments available); fixed wording: "Static AST finding:
these assets appear to compute similarly named metrics with different definitions. This is not a
claim that either definition is wrong."

Deliverables: `runs/<repo>-<metric>/findings.json` + `index.html` per repo×metric;
`realworld/findings/` triage notes (done by **Aug 4**); `examples/real_gitlab.html` committed;
`configs/real_repos.yml` (url/ref/dialect/model_paths/metric hints per repo).

Acceptance (executable — the divergence itself is a STRETCH goal, not acceptance):
`findings.json` validates against a committed JSON schema; `jq '.summary.parsed_files > 50'` true
for gitlab; UNKNOWN-rate stated per repo; if no finding survives triage, the coda text is exactly
the honest "static scan attempted; no high-confidence un-planted divergence found yet".

---

## WP-18 `e2e+ci` — claude — deps: WP-11, WP-13–16 — Aug 1–7

**Prompt (Claude agent, tool access):**

[CTX]

Make the whole demo reproducible by a stranger.

Deliverables:

1. `scripts/e2e_demo.sh` — from clean docker: quickstart → compose → seed/build → ingest →
   `metriccourt run --metric revenue --write-back` → agent question (skip cleanly if not
   configured) → open report. Idempotent, < 10 min, fails loudly with the failing step named.
2. Extend `.github/workflows/ci.yml`: unit job (as-is) + a `--no-llm` toy pipeline job (manifest
   fixture → run → validate run_result.json) on every push.
3. README quickstart: prerequisites (Docker RAM note), 5-command happy path, troubleshooting,
   honest-limits section (§6.4 text), architecture diagram (mermaid).

Acceptance: fresh-clone dry run executed in a **clean container or cloud-agent session with an
empty home dir**, following ONLY the README — transcript committed to the PR. CI green on push.

---

## WP-19 `rehearsal` — claude — deps: WP-14, WP-17, WP-18 — Aug 1–5

**Prompt (Claude agent, tool access):**

[CTX]

Deliverables: `docs/demo_script.md` — beat-by-beat (hook → messy catalog → before-shot →
`metriccourt run` + verdict report walk → write-back receipt in DataHub UI → after-shot →
seed-verified numbers match → real-repo coda → limits/close), each beat with target seconds,
total < 3:00; every claim annotated with the committed artifact that proves it. Execute 2 full
rehearsals against the live demo env; record both (screen capture); capture before/after agent
shots as stills (backup footage if the live agent re-rolls badly).

Acceptance: one rehearsal recording < 3:00 wall time; artifact-traceability column complete;
stills committed.

---

## WP-19b `video-rough-cut` — claude — deps: WP-19 — Aug 5–6 (rough cut by Aug 6)

**Prompt (Claude agent, tool access):**

[CTX]

Turn rehearsal material into a rough cut NOW so Aug 8–9 is edit-and-upload only. Deliverables:
narration script finalized from `docs/demo_script.md`; voiceover recorded (builder narrates,
English); beats assembled over the best rehearsal capture + stills; title/end cards with repo URL;
rough cut exported and watchable end-to-end (< 3:00), stored under `docs/video/`; a punch-list of
remaining edits for the final cut.

Acceptance: rough cut file exists, plays end-to-end, < 3:00; punch-list committed.

---

## WP-20a `devpost-draft` — claude — deps: none — **Aug 1**

**Prompt (Claude agent, tool access):**

[CTX]

Create the draft Devpost entry TODAY and enumerate every required field so nothing is discovered on
deadline day. Deliverables: draft entry created on the hackathon's Devpost page;
`docs/devpost_checklist.md` listing EVERY required form field copied from the live form — expected
at minimum: project name, tagline, description, built-with tags, repo link, **publicly hosted video
URL (YouTube/Vimeo — a repo file does not qualify)**, screenshots/gallery images, team, testing
instructions, OSS license — each with its current draft value or an owner+date. Flag any field we
cannot yet fill.

Acceptance: draft entry exists (screenshot in PR); checklist committed with zero unknown-required
fields.

---

## WP-20 `submission` — claude — deps: WP-19b, WP-20a — Aug 8–9 (submit **Aug 9**)

**Prompt (Claude agent, tool access):**

[CTX]

Final assembly, edit-and-upload only (rough cut exists; checklist exists). Deliverables: final
video cut from WP-19b punch-list, uploaded public (YouTube/Vimeo), captions on; README final pass
(arch diagram, honest-limits, quickstart verified once more); Devpost entry completed from
`docs/devpost_checklist.md` and **submitted Aug 9** (Aug 10 is buffer, not the plan); screenshots =
exhibit-table grid + before/after agent shots + write-back receipt.

Acceptance: submission confirmed on Devpost; every link (video, repo, examples) opened successfully
in an incognito browser; judging-criteria checklist (all five criteria) ticked with evidence links.

---

## WP-21 `oss-bonus` — claude — STRETCH, only if WP-20 submitted — deps: WP-13, WP-20 — Aug 9–10

**Prompt (Claude agent, tool access):**

[CTX]

OSS contribution bonus. FIRST: verify the actual upstream repo for DataHub skills — the name
`datahub-project/datahub-skills` is UNVERIFIED; search the datahub-project org and docs for the
real skills/contrib target, record it, and only then open the PR. Deliverables: `metric-reconcile`
Skill PR to the verified upstream (wraps `metriccourt run` + `writeback` for an agent context);
`docs/rfc_metric_definition_aspect.md` — RFC proposing a first-class MetricDefinition aspect,
grounded in what WP-03/WP-13 proved about structured-properties support; both links added to the
Devpost entry.

Acceptance: PR and RFC URLs live and referenced from Devpost. If the upstream cannot be verified,
publish the Skill in-repo under `contrib/` and note it — do not PR a guessed repo.
