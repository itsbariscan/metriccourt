#!/usr/bin/env bash
# WP-01: bring the whole demo up. Idempotent — safe to re-run.
# compose up -> wait pg healthy -> seed schemas + placeholder table ->
# dbt seed/build/docs (when the WP-05 dbt project exists) -> datahub ingest -> banner.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Load .env if present (template: .env.example); keep already-exported vars.
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

PG_USER="${METRICCOURT_PG_USER:-metriccourt}"
PG_DB="${METRICCOURT_PG_DB:-metriccourt}"
GMS="${DATAHUB_GMS_URL:-http://localhost:8080}"
FRONTEND="${DATAHUB_FRONTEND_URL:-http://localhost:9002}"
COMPOSE=(docker compose -f demo/docker-compose.yml)

VENV_BIN="${REPO_ROOT}/.venv/bin"
DBT_BIN="${VENV_BIN}/dbt";      [ -x "$DBT_BIN" ]      || DBT_BIN="dbt"
DATAHUB_BIN="${VENV_BIN}/datahub"; [ -x "$DATAHUB_BIN" ] || DATAHUB_BIN="datahub"

echo "==> [1/5] postgres up"
"${COMPOSE[@]}" up -d

echo "==> [2/5] waiting for postgres to be healthy"
for i in $(seq 1 30); do
  status="$("${COMPOSE[@]}" ps --format '{{.Health}}' postgres 2>/dev/null || true)"
  [ "$status" = "healthy" ] && break
  sleep 2
done
if [ "${status:-}" != "healthy" ]; then
  echo "ERROR: postgres did not become healthy" >&2
  "${COMPOSE[@]}" ps >&2
  exit 1
fi
echo "postgres: healthy"

echo "==> [3/5] schemas + placeholder table (idempotent)"
"${COMPOSE[@]}" exec -T postgres psql -v ON_ERROR_STOP=1 -U "$PG_USER" -d "$PG_DB" <<'SQL'
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS analytics;
-- Throwaway WP-01 table: exists only so ingestion + assert_urn_exists can be
-- verified before the WP-05 dbt project lands. WP-05 replaces it with real models.
CREATE TABLE IF NOT EXISTS analytics.placeholder_check (
  id INT PRIMARY KEY,
  note TEXT
);
INSERT INTO analytics.placeholder_check (id, note)
VALUES (1, 'WP-01 environment placeholder')
ON CONFLICT (id) DO NOTHING;
SQL

echo "==> [4/5] dbt build + docs"
if [ -f demo/dbt/dbt_project.yml ]; then
  "$DBT_BIN" seed          --project-dir demo/dbt --profiles-dir demo/dbt
  "$DBT_BIN" build         --project-dir demo/dbt --profiles-dir demo/dbt
  "$DBT_BIN" docs generate --project-dir demo/dbt --profiles-dir demo/dbt
else
  echo "SKIP: demo/dbt/dbt_project.yml not found (dbt project lands in WP-05)"
fi

echo "==> [5/5] DataHub ingestion"
if curl -sf --max-time 10 "${GMS}/health" >/dev/null 2>&1; then
  "$DATAHUB_BIN" ingest -c demo/recipes/postgres.yml
  if [ -f demo/dbt/target/manifest.json ]; then
    "$DATAHUB_BIN" ingest -c demo/recipes/dbt.yml
  else
    echo "SKIP: demo/dbt/target/manifest.json not found (dbt project lands in WP-05)"
  fi
else
  echo "SKIP: DataHub GMS not reachable at ${GMS} — run scripts/setup_datahub.sh first" >&2
fi

cat <<BANNER

============================================================
 MetricCourt demo is up
   Postgres:        localhost:${METRICCOURT_PG_PORT:-5433}  (db=${PG_DB} user=${PG_USER})
   DataHub UI:      ${FRONTEND}
   DataHub GMS:     ${GMS}   (health: ${GMS}/health)
 Verify:            scripts/assert_datahub.sh health
============================================================
BANNER
