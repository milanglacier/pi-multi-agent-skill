.PHONY: check check-full e2e token-count

check:
	uvx ruff check .
	uvx ruff format --check .
	uvx pyrefly check
	python3 -m unittest discover tests

check-full: check
	uv run --no-project --python 3.9 python -m unittest discover tests

# Runs the scripts against the pi version in package-lock.json, to catch Pi
# releases that break the pi flags, RPC protocol or session files they use.
e2e: node_modules/.package-lock.json
	python3 -m unittest discover -s tests/e2e

node_modules/.package-lock.json: package-lock.json
	npm ci

token-count:
	python3 scripts/count_tokens.py
