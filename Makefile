.PHONY: install test test-unit test-int test-e2e lint preflight

install:
	pip install -e ".[dev]"

test:
	pytest tests/ -v

test-unit:
	pytest tests/unit/ -v

test-int:
	pytest tests/integration/ -v

test-e2e:
	pytest tests/e2e/ -v

lint:
	ruff check src/ tests/

preflight:
	python scripts/demo_preflight.py
