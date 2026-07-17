.PHONY: test lint regen-goldens

test:
	pytest tests/unit

lint:
	lint-imports

# Rebuild golden fixtures from frozen inputs (extended by later packets).
regen-goldens:
	PYTHONPATH=src python -c "import runpy; runpy.run_path('tests/unit/test_semantics_extract.py')['regen_goldens']()"
