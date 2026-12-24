.PHONY: install dev test lint build compose-up compose-down

install:
	UV_CACHE_DIR=/tmp/file-review-uv-cache uv sync --python 3.12
	cd frontend && npm install

test:
	UV_CACHE_DIR=/tmp/file-review-uv-cache uv run pytest backend/tests -q

lint:
	UV_CACHE_DIR=/tmp/file-review-uv-cache uv run ruff check backend/src backend/tests

build:
	cd frontend && npm run build

dev:
	UV_CACHE_DIR=/tmp/file-review-uv-cache uv run uvicorn file_review.api:app --app-dir backend/src --reload --port 8000

compose-up:
	docker compose up --build

compose-down:
	docker compose down
