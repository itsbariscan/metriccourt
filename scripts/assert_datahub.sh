#!/usr/bin/env bash
# WP-01: executable DataHub assertions — no UI steps. Re-used by WP-05.
#
# Usage:
#   scripts/assert_datahub.sh health
#   scripts/assert_datahub.sh assert_urn_exists '<dataset urn>'
#   scripts/assert_datahub.sh assert_sibling_pair <dbt_node_name>
#
# Env (all optional): DATAHUB_GMS_URL (default http://localhost:8080),
# DATAHUB_TOKEN (Bearer token when metadata-service auth is on),
# METRICCOURT_PG_DB (default metriccourt), PLATFORM_INSTANCE (default metriccourt),
# DBT_SCHEMA (default analytics) — used to build the dbt urn in assert_sibling_pair.
set -euo pipefail

GMS="${DATAHUB_GMS_URL:-http://localhost:8080}"
# Health endpoint for the acryl-datahub 1.3.x quickstart: GMS serves a plain
# /health on port 8080 that returns HTTP 200 when up (verified against the
# quickstart pinned by acryl-datahub CLI 1.3.1.7.post3). Hard-coded per spec.
HEALTH_URL="${GMS}/health"
GRAPHQL_URL="${GMS}/api/graphql"

PLATFORM_INSTANCE="${PLATFORM_INSTANCE:-metriccourt}"
PG_DB="${METRICCOURT_PG_DB:-metriccourt}"
DBT_SCHEMA="${DBT_SCHEMA:-analytics}"

auth_args=()
if [ -n "${DATAHUB_TOKEN:-}" ]; then
  auth_args=(-H "Authorization: Bearer ${DATAHUB_TOKEN}")
fi

graphql() {
  # $1 = full JSON body {"query": ...}
  curl -sf --max-time 20 ${auth_args[@]+"${auth_args[@]}"} \
    -H 'Content-Type: application/json' \
    -X POST "$GRAPHQL_URL" \
    -d "$1"
}

cmd_health() {
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 ${auth_args[@]+"${auth_args[@]}"} "$HEALTH_URL" || true)"
  if [ "$code" = "200" ]; then
    echo "OK: GMS health ${HEALTH_URL} -> 200"
    return 0
  fi
  echo "FAIL: GMS health ${HEALTH_URL} -> ${code:-no-response}" >&2
  return 1
}

cmd_assert_urn_exists() {
  local urn="${1:?usage: assert_urn_exists <urn>}"
  local body resp
  body="$(printf '{"query":"query q($urn: String!) { dataset(urn: $urn) { urn } }","variables":{"urn":"%s"}}' "$urn")"
  resp="$(graphql "$body")" || { echo "FAIL: GraphQL request to ${GRAPHQL_URL} failed" >&2; return 1; }
  if printf '%s' "$resp" | grep -q '"dataset":{"urn"'; then
    echo "OK: urn exists: $urn"
    return 0
  fi
  echo "FAIL: urn not found: $urn" >&2
  echo "GraphQL response: $resp" >&2
  return 1
}

cmd_assert_sibling_pair() {
  local node="${1:?usage: assert_sibling_pair <dbt_node_name>}"
  # dbt dataset urn shape produced by demo/recipes/dbt.yml
  # (platform_instance.database.schema.node, env DEV):
  local dbt_urn="urn:li:dataset:(urn:li:dataPlatform:dbt,${PLATFORM_INSTANCE}.${PG_DB}.${DBT_SCHEMA}.${node},DEV)"
  local body resp
  body="$(printf '{"query":"query q($urn: String!) { dataset(urn: $urn) { urn siblingsSearch(input: {query: \\"*\\", count: 10}) { searchResults { entity { urn } } } siblings { isPrimary siblings { urn } } } }","variables":{"urn":"%s"}}' "$dbt_urn")"
  resp="$(graphql "$body")" || { echo "FAIL: GraphQL request to ${GRAPHQL_URL} failed" >&2; return 1; }
  if ! printf '%s' "$resp" | grep -q '"dataset":{"urn"'; then
    echo "FAIL: dbt node not found in DataHub: $dbt_urn" >&2
    echo "GraphQL response: $resp" >&2
    return 1
  fi
  if printf '%s' "$resp" | grep -q 'urn:li:dataPlatform:postgres,'"${PLATFORM_INSTANCE}"'\.'; then
    echo "OK: dbt node '${node}' is siblinged with a postgres dataset (instance ${PLATFORM_INSTANCE})"
    return 0
  fi
  echo "FAIL: dbt node '${node}' exists but has no postgres sibling — check that" >&2
  echo "      platform_instance/target_platform_instance match in demo/recipes/*.yml" >&2
  echo "GraphQL response: $resp" >&2
  return 1
}

case "${1:-}" in
  health)              shift; cmd_health "$@" ;;
  assert_urn_exists)   shift; cmd_assert_urn_exists "$@" ;;
  assert_sibling_pair) shift; cmd_assert_sibling_pair "$@" ;;
  *)
    echo "usage: $0 {health|assert_urn_exists <urn>|assert_sibling_pair <dbt_node_name>}" >&2
    exit 2
    ;;
esac
