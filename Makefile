.PHONY: check test lint
check: lint test
lint:
	uv lock --check
	uv run --all-extras ruff check .
	uv run --all-extras ruff format --check .
	uv run --all-extras mypy src
test:
	uv run --all-extras pytest -q
