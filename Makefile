.PHONY: install lint typecheck test check run ui seed ingest eval

install:
	uv sync --all-groups

lint:
	uv run ruff check src tests

typecheck:
	uv run mypy src

test:
	uv run pytest

check: lint typecheck test

run:
	uv run uvicorn skyline.main:app --reload --reload-dir src --app-dir src

ui:
	uv run streamlit run src/skyline/dashboard.py --server.address 127.0.0.1 --server.port 8501

seed:
	uv run python -m skyline.cli seed

ingest:
	uv run python -m skyline.cli ingest

eval:
	uv run python -m skyline.cli eval
