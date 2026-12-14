# OpenJEV developer tasks. Uses the local .venv if present, else system python.
PY ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)
PORT ?= 8008

.PHONY: help install fmt lint type test cov check schema demo serve docker-build docker-run clean

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-14s\033[0m %s\n",$$1,$$2}'

install: ## install the package with dev + model extras (editable)
	$(PY) -m pip install -e ".[dev]"

fmt: ## auto-fix lint + import order
	$(PY) -m ruff check --fix openjev tests
	$(PY) -m ruff format openjev tests

lint: ## ruff lint (no changes)
	$(PY) -m ruff check openjev tests integrations/pi

type: ## mypy type check
	$(PY) -m mypy openjev integrations/pi

test: ## run the test suite
	$(PY) -m pytest

cov: ## run tests with coverage report
	$(PY) -m pytest --cov=openjev --cov-report=term-missing

check: lint type test ## the full gate CI runs

schema: ## print the decision-request JSON Schema
	$(PY) -m openjev.cli schema

demo: ## generate synthetic data and evaluate the stub backend over it
	$(PY) -m openjev.cli datagen runs/demo.jsonl -n 500 --seed 1
	$(PY) -m openjev.cli evaluate runs/demo.jsonl

serve: ## run the service locally (stub backend)
	$(PY) -m openjev.cli serve --host 127.0.0.1 --port $(PORT)

docker-build: ## build the CPU/stub image
	docker build -t openjev:0.1.0 .

docker-run: ## run the image
	docker run --rm -p $(PORT):8008 openjev:0.1.0

clean: ## remove caches and build artefacts
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov build dist runs
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
