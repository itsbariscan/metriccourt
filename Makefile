.PHONY: test lint regen-goldens

test:
	pytest tests/unit

lint:
	lint-imports

# Placeholder: later packets extend this to regenerate golden files.
regen-goldens:
	@echo "regen-goldens: nothing to regenerate yet (extended by later packets)"
