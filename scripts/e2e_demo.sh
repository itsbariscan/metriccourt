#!/usr/bin/env bash
# WP-18: one-shot end-to-end demo — from clean docker to an open verdict report.
#
#   quickstart -> compose/seed/build/ingest -> sibling re-ingest ->
#   metriccourt run --metric revenue --write-back -> agent question
#   (skipped cleanly when the analytics agent is not configured) -> open report.
#
# Idempotent: every step is safe to re-run; already-healthy services are reused.
# Fails loudly: the first failing step aborts the run and names itself.
#
# Env knobs (all optional):
#   DATAHUB_GMS_URL        default http://localhost:8080
#   METRICCOURT_METRIC     default revenue
#   METRICCOURT_LLM=1      enable LLM narration (default: --no-llm, deterministic)
#   ANALYTICS_AGENT_URL    default http://localhost:8100 (skipped when down)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

GMS="${DATAHUB_GMS_URL:-http://localhost:8080}"
METRIC="${METRICCOURT_METRIC:-revenue}"
AGENT_URL="${ANALYTICS_AGENT_URL:-http://localhost:8100}"
OUT_DIR="runs/e2e_${METRIC}"

VENV_BIN="${REPO_ROOT}/.venv/bin"
PY="${VENV_BIN}/python";        [ -x "$PY" ]          || PY="python3"
DATAHUB_BIN="${VENV_BIN}/datahub"; [ -x "$DATAHUB_BIN" ] || DATAHUB_BIN="datahub"

CURRENT_STEP="(startup)"
trap 'echo; echo "E2E FAILED at step: ${CURRENT_STEP}" >&2' ERR

step() { # step <name> — announce and record the current step
  CURRENT_STEP="$1"
  echo
  echo "==> ${CURRENT_STEP}"
}

gms_healthy() {
  [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "${GMS}/health" || true)" = "200" ]
}

step "[1/6] DataHub quickstart"
if gms_healthy; then
  echo "GMS already healthy at ${GMS} — skipping quickstart (idempotent)."
else
  bash scripts/setup_datahub.sh
  gms_healthy || { echo "GMS still unhealthy after quickstart" >&2; exit 1; }
fi

step "[2/6] demo warehouse: compose + seed + dbt build + ingest"
bash scripts/demo_up.sh

step "[3/6] sibling re-ingest (postgres AFTER dbt, per WP-05 note)"
# demo_up.sh ingests postgres first, then dbt; the dbt<->postgres sibling
# association hook fires on postgres-side events only once the dbt nodes are
# already indexed — so re-run the postgres recipe last (idempotent).
"$DATAHUB_BIN" ingest -c demo/recipes/postgres.yml

step "[4/6] metriccourt run --metric ${METRIC} --write-back"
LLM_FLAG="--no-llm"
[ "${METRICCOURT_LLM:-0}" = "1" ] && LLM_FLAG=""
mkdir -p "$OUT_DIR"
# shellcheck disable=SC2086
PYTHONPATH="${REPO_ROOT}/src" "$PY" -m metriccourt.cli run \
  --metric "$METRIC" \
  --config configs/metriccourt.demo.yml \
  --manifest demo/dbt/target/manifest.json \
  --datahub-url "$GMS" \
  --write-back \
  $LLM_FLAG \
  --out "$OUT_DIR"
[ -f "${OUT_DIR}/run_result.json" ] || { echo "run_result.json missing" >&2; exit 1; }

step "[5/6] analytics agent question (optional)"
if curl -sf --max-time 5 "${AGENT_URL}/api/engines" >/dev/null 2>&1; then
  QUESTION="Which asset is the canonical source for ${METRIC}, and which assets are tagged metric_nonconforming?"
  CID="$(curl -sf -X POST "${AGENT_URL}/api/conversations" \
        -H 'content-type: application/json' \
        -d "{\"title\":\"e2e_${METRIC}\",\"engine_name\":\"metriccourt\"}" \
        | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
  echo "conversation: ${CID} — asking: ${QUESTION}"
  curl -sN --max-time 180 -X POST "${AGENT_URL}/api/conversations/${CID}/messages" \
        -H 'content-type: application/json' \
        -d "{\"text\":\"${QUESTION}\"}" | tail -20 || true
  echo
  echo -n "context quality: "
  curl -sf "${AGENT_URL}/api/conversations/${CID}/quality" || echo "(unavailable)"
  echo
else
  echo "SKIP: analytics agent not configured at ${AGENT_URL}"
  echo "      (see docs/agent_smoke.md — it runs from its own 3.11+ venv;"
  echo "       remember DATAHUB_GMS_TOKEN=dummy-token against the no-auth quickstart)"
fi

step "[6/6] open report"
REPORT="${OUT_DIR}/index.html"
[ -f "$REPORT" ] || { echo "report missing: ${REPORT}" >&2; exit 1; }
echo "report: ${REPORT}"
if command -v open >/dev/null 2>&1 && [ "${METRICCOURT_NO_OPEN:-0}" != "1" ]; then
  open "$REPORT"
fi

CURRENT_STEP="(done)"
echo
echo "============================================================"
echo " E2E OK — metric=${METRIC}"
echo "   run record: ${OUT_DIR}/run_result.json"
echo "   report:     ${REPORT}"
echo "   DataHub UI: ${DATAHUB_FRONTEND_URL:-http://localhost:9002}"
echo "============================================================"
