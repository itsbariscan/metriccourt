# MetricCourt

**Which revenue number is right?** MetricCourt finds every asset computing the same business
metric in a dbt + DataHub stack, proves mechanically *why* their definitions diverge, writes ONE
canonical definition back to DataHub — and then DataHub's own Analytics Agent answers from it.

Built for [Build with DataHub: The Agent Hackathon](https://datahub.devpost.com/), 2026.

Status: under construction (sprint in progress). See PLAN.md.

## Environment

Set up by WP-01 (`scripts/setup_datahub.sh`, `scripts/demo_up.sh`, `demo/docker-compose.yml`).

| What | Value |
| --- | --- |
| `acryl-datahub` version | `1.3.1.7.post3` |
| `datahub --version` output | `acryl-datahub, version 1.3.1.7.post3` |
| Quickstart image tag | pinned by the CLI to its own version (`v1.3.1.7` for `acryldata/datahub-*` images); verify with `docker ps` after the first quickstart run |
| Docker Desktop RAM | 12 GB (`docker info` reports MemTotal 12601012224 bytes ~ 11.7 GiB) |
| GMS health endpoint | `http://localhost:8080/health` (returns HTTP 200 when up; used by `scripts/assert_datahub.sh health`) |
| GraphQL endpoint | `http://localhost:8080/api/graphql` |
| Demo Postgres | `postgres:16`, host port `5433` by default (5432 is often taken locally) |

Env vars: copy `.env.example` to `.env` and fill in; everything has working local defaults.
Bring-up order: `scripts/setup_datahub.sh` (DataHub quickstart) then `scripts/demo_up.sh`
(postgres + schemas + placeholder + dbt + ingestion). Verify: `scripts/assert_datahub.sh health`.
