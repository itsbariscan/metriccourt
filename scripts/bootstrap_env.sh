#!/bin/bash
# One-time environment bootstrap: venv, deps, DataHub CLI, quickstart.
set -x
cd "$(dirname "$0")/.."
echo "=== [1/4] venv + fast deps ==="
python3 -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q pydantic sqlglot typer jinja2 pyyaml requests pytest ruff duckdb || exit 1
echo "=== [2/4] dbt + datahub CLI (slow) ==="
./.venv/bin/pip install -q 'acryl-datahub[dbt,postgres]' dbt-core dbt-postgres psycopg2-binary || exit 2
./.venv/bin/datahub version
echo "=== [3/4] DataHub quickstart (slow image pull) ==="
./.venv/bin/datahub docker quickstart --no-pull-images 2>/dev/null || ./.venv/bin/datahub docker quickstart || exit 3
echo "=== [4/4] health ==="
sleep 5
curl -sf http://localhost:9002/ >/dev/null && echo "FRONTEND_OK"
curl -sf http://localhost:8080/health && echo && echo "GMS_OK"
echo "BOOTSTRAP_DONE"
