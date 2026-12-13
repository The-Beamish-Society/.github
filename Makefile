PYTHON := .venv/bin/python

.DEFAULT_GOAL := help
.PHONY: help setup lint test check

help: ## What you can run here
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "make %-8s %s\n", $$1, $$2 }' Makefile

setup: ## Get ready from a clean checkout
	python3 -m venv .venv
	$(PYTHON) -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt

lint: ## Style and obvious mistakes
	$(PYTHON) -m ruff check .
	.venv/bin/zizmor --offline --min-severity medium --quiet .github/workflows/

test: ## The tests
	$(PYTHON) -m unittest discover -s tests -t .

check: lint test ## Everything CI runs through make
