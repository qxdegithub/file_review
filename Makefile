.PHONY: install dev test lint build compose-up compose-down docker-test docker-smoke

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

docker-test:
	docker compose --profile test build
	docker compose --profile test run --rm test

docker-smoke:
	docker compose up -d --build --wait
	docker compose --profile test run --rm smoke
