#!/usr/bin/env bash
# WP-01: bring up the DataHub quickstart stack on macOS (Apple Silicon).
# Checks Docker Desktop memory first: quickstart + demo postgres + agent need ~8-12 GB.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATAHUB_BIN="${REPO_ROOT}/.venv/bin/datahub"
[ -x "$DATAHUB_BIN" ] || DATAHUB_BIN="datahub"

MIN_MEM_BYTES=$((10 * 1024 * 1024 * 1024)) # 10 GiB

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker is not running. Start Docker Desktop and retry." >&2
  exit 1
fi

MEM_BYTES="$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)"
if [ "${MEM_BYTES:-0}" -lt "$MIN_MEM_BYTES" ]; then
  MEM_GB=$(awk -v b="$MEM_BYTES" 'BEGIN { printf "%.1f", b / 1073741824 }')
  echo "WARNING: Docker Desktop memory is ${MEM_GB} GiB (< 10 GiB)." >&2
  echo "         DataHub quickstart + postgres + agent need ~8-12 GB on Apple Silicon." >&2
  echo "         Raise it in Docker Desktop > Settings > Resources > Memory." >&2
else
  echo "Docker memory OK: $(awk -v b="$MEM_BYTES" 'BEGIN { printf "%.1f", b / 1073741824 }') GiB"
fi

echo "Running: $DATAHUB_BIN docker quickstart"
"$DATAHUB_BIN" docker quickstart "$@"

echo "Quickstart done. Verify with: scripts/assert_datahub.sh health"
