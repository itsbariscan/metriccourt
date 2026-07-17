WP-01: `scripts/assert_datahub.sh health` exit 0 — deferred, needs DataHub quickstart GMS (bootstrap still pulling images; postgres side verified)
WP-01: `datahub ingest -c demo/recipes/postgres.yml` + `assert_urn_exists` on `urn:li:dataset:(urn:li:dataPlatform:postgres,metriccourt.metriccourt.analytics.placeholder_check,DEV)` — deferred, needs DataHub quickstart GMS
WP-01: confirm quickstart image tag in README "Environment" via `docker ps` — deferred, needs DataHub quickstart GMS
WP-04: verify au_local (America/New_York day-bucket) expected numbers against live Postgres — deferred, needs postgres
