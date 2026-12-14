.PHONY: check test lint
check: lint test
lint:
	uv lock --check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src
test:
	uv run pytest -q
