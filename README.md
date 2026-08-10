# MetricCourt

**Which revenue number is right?** MetricCourt finds every asset computing the same business
metric in a dbt + DataHub stack, proves mechanically *why* their definitions diverge, writes ONE
canonical definition back to DataHub — and then DataHub's own Analytics Agent answers from it.

Built for [Build with DataHub: The Agent Hackathon](https://datahub.devpost.com/), 2026.

## Architecture

```mermaid
flowchart LR
    subgraph Warehouse["Demo warehouse (Postgres :5433)"]
        seeds[dbt seeds] --> marts["12 mart models<br/>(fct_revenue + 5 planted rev_* divergences,<br/>fct_active_users + 5 au_*)"]
    end

    subgraph Engine["MetricCourt engine (deterministic, no LLM required)"]
        manifest["dbt manifest.json"] --> parse["parse/<br/>SQL normalize (sqlglot)"]
        parse --> analysis["analysis/<br/>semantic fingerprints"]
        analysis --> diff["diff/<br/>P1–P5 divergence rules"]
        diff --> verdict["run_result.json<br/>MetricVerdict"]
    end

    subgraph DataHub["DataHub OSS quickstart (:8080 / :9002)"]
        catalog["Catalog<br/>(postgres + dbt siblings)"]
        writeback["write-back:<br/>glossary term, tags,<br/>doc blocks, structured props"]
    end

    marts -->|dbt build| manifest
    marts -->|"datahub ingest (recipes)"| catalog
    verdict -->|"metriccourt writeback"| writeback --> catalog
    verdict --> report["Courtroom HTML report"]
    catalog --> agent["DataHub Analytics Agent<br/>(grounded answers, quality score)"]
```

## Prerequisites

- **Docker Desktop with ≥ 10 GiB RAM allocated** (Settings → Resources → Memory). The DataHub
  quickstart + demo Postgres + optional Analytics Agent need ~8–12 GB on Apple Silicon;
  `scripts/setup_datahub.sh` checks and warns. First quickstart run pulls several GB of images.
- **Python 3.11+** (3.12 recommended; `datahub-analytics-agent` needs ≥ 3.11).
- `git`, `curl`, and free host ports **8080, 9002** (DataHub) and **5433** (demo Postgres —
  5432 is deliberately avoided because it is often taken locally).

## Quickstart (5 commands)

```bash
git clone https://github.com/itsbariscan/metriccourt && cd metriccourt
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev,datahub]" \
    pydantic-settings dbt-core dbt-postgres psycopg2-binary 'acryl-datahub[dbt,postgres]'
scripts/setup_datahub.sh     # DataHub OSS quickstart (slow first time: image pulls)
scripts/demo_up.sh           # Postgres + schemas + dbt seed/build + DataHub ingestion
make e2e                     # full pipeline: run -> write-back -> report (opens in browser)
```

`make e2e` (= `scripts/e2e_demo.sh`) is idempotent and fails loudly with the failing step named.
It runs `metriccourt run --metric revenue --write-back` against the live stack, asks the
Analytics Agent a question when one is configured (skips cleanly otherwise — see
`docs/agent_smoke.md`), and opens the courtroom HTML report.

Individual pieces, once the stack is up:

```bash
# engine only (offline, deterministic, no services needed):
metriccourt run --metric revenue --config configs/metriccourt.demo.yml \
    --manifest tests/fixtures/manifests/demo_manifest.json --no-llm --out out/demo

# preview what write-back would touch, then re-render the report:
metriccourt writeback --record out/demo/run_result.json --dry-run
metriccourt report   --record out/demo/run_result.json --out out/report

# verify DataHub state:
scripts/assert_datahub.sh health
scripts/assert_datahub.sh assert_sibling_pair fct_revenue
```

## Environment

Set up by WP-01 (`scripts/setup_datahub.sh`, `scripts/demo_up.sh`, `demo/docker-compose.yml`).

| What | Value |
| --- | --- |
| `acryl-datahub` version | `1.6.0.15` (last verified end-to-end 2026-08-10; the write path has stayed green across `1.3.1.7` → `1.6.0.15`) |
| Quickstart image tag | chosen by the CLI's own quickstart version map, **not** by the installed CLI version — `1.6.0.15` resolves `docker_tag=v1.7.0` for `acryldata/datahub-*`. Verify with `docker ps` after the first quickstart run |
| Docker Desktop RAM | 12 GB (`docker info` reports MemTotal 12601012224 bytes ~ 11.7 GiB) |
| GMS health endpoint | `http://localhost:8080/health` (returns HTTP 200 when up; used by `scripts/assert_datahub.sh health`) |
| GraphQL endpoint | `http://localhost:8080/api/graphql` |
| Demo Postgres | `postgres:16`, host port `5433` by default (5432 is often taken locally) |

Env vars: copy `.env.example` to `.env` and fill in; everything has working local defaults.

## Testing & CI

```bash
make test              # unit suite — offline, fast, no services
make test-integration  # live-stack suite (pytest -m integration) — skips cleanly when services are down
make e2e               # shell-script end-to-end (scripts/e2e_demo.sh)
```

GitHub Actions (`.github/workflows/ci.yml`) runs on every push: the unit + lint job and a
`toy-pipeline` job that executes the full `--no-llm` pipeline on the checked-in manifest
fixtures and validates `run_result.json`. The heavyweight live-stack `integration` job
(DataHub quickstart on the runner) only runs when a pull request is given the
**`integration`** label.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Quickstart containers crash-loop / OOM | Raise Docker Desktop memory to ≥ 10 GiB (Settings → Resources), then `datahub docker quickstart` again. |
| `GMS health ... -> no-response` | Quickstart still booting (first boot can take minutes) — poll `scripts/assert_datahub.sh health`; if it never comes up, `datahub docker quickstart` is safe to re-run. |
| Port 5433 or 8080/9002 already in use | Stop the conflicting service, or set `METRICCOURT_PG_PORT` in `.env` (Postgres); DataHub ports are fixed by the quickstart. |
| `dbt build` cannot connect | Demo Postgres not up/healthy: `docker compose -f demo/docker-compose.yml up -d`, then re-run `scripts/demo_up.sh`. |
| dbt nodes have no postgres siblings in DataHub | Ingestion order matters: re-run `datahub ingest -c demo/recipes/postgres.yml` AFTER the dbt recipe (`scripts/e2e_demo.sh` step 3 does this for you). |
| Analytics Agent finds zero DataHub tools | Set `DATAHUB_GMS_TOKEN=dummy-token` — the agent only builds its grounding tools when the token is non-empty, even against the no-auth quickstart (see `docs/agent_smoke.md`). |
| Analytics Agent won't install in `.venv` | It needs Python ≥ 3.11 and is an out-of-repo network service — run it from its own venv (`uv venv --python python3.12`), per `docs/agent_smoke.md`. |
| `metriccourt: command not found` | Install the package (`pip install -e .`) or use `PYTHONPATH=src python -m metriccourt.cli ...`. |

## Known limits (honesty is a feature)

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

See `PLAN.md` for the full design and `PACKETS.md` for the build log.
