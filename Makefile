# Local release. The modelling and JS lockfiles are independent.
PY := .venv/bin/python
export PYTHONPATH := $(CURDIR)/src:$(CURDIR)
export PYTHONNOUSERSITE := 1
export STREAMLIT_BROWSER_GATHER_USAGE_STATS := false
unexport FULFILMENT_TRACE FULFILMENT_PRIVATE_TESTS
unexport FULFILMENT_LANGFUSE_URL HISTORY_PORT API_EXPLANATIONS API_MODEL
unexport FULFILMENT_RETRIEVAL_TEST_DSN API_TEST_CLUSTER OPENAI_API_KEY
.PHONY: help setup setup-demo frontend demo stop smoke test sql evaluation verify manifest

help:
	@echo 'make setup | setup-demo | demo | stop | smoke | test | sql | evaluation | verify'

setup:
	uv sync --locked --inexact
	$(MAKE) setup-demo

setup-demo:
	@test -x $(PY) || uv venv --python 3.12 .venv
	uv pip install --python $(PY) -r requirements-release.txt
	uv pip check --python $(PY)
	npm --prefix frontend ci --no-audit --no-fund
	$(MAKE) frontend

frontend:
	npm --prefix frontend run build

demo stop smoke evaluation:
	$(PY) scripts/release.py $@

test:
	$(PY) -m pytest -q -rs

sql:
	scripts/release_sql.sh

manifest:
	$(PY) scripts/release_manifest.py

verify: manifest
	$(MAKE) frontend
	$(MAKE) sql
	$(MAKE) test
	$(MAKE) evaluation
	$(MAKE) smoke
