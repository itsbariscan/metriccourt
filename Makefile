.PHONY: test lint regen-goldens e2e test-integration

test:
	pytest tests/unit

lint:
	lint-imports

# Full live-stack pipeline (quickstart -> build -> ingest -> run -> report).
e2e:
	bash scripts/e2e_demo.sh

# Pytest flavor of the e2e pipeline + the other live-service integration tests.
# Skips cleanly when Postgres :5433 / DataHub GMS :8080 are not up.
test-integration:
	pytest -m integration tests/integration

# Rebuild golden fixtures from frozen inputs (extended by later packets).
regen-goldens:
	PYTHONPATH=src python -c "import runpy; runpy.run_path('tests/unit/test_semantics_extract.py')['regen_goldens']()"
