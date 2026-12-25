.PHONY: install dev test test-unit test-integration test-security test-fault \
	test-boundary test-performance test-smoke test-coverage test-frontend lint \
	build compose-up compose-down docker-test docker-smoke

UV_RUN = UV_CACHE_DIR=/tmp/file-review-uv-cache uv run --no-sync

install:
	UV_CACHE_DIR=/tmp/file-review-uv-cache uv sync --python 3.12
	cd frontend && npm install

test:
	$(UV_RUN) pytest backend/tests -q

test-unit:
	$(UV_RUN) pytest -m unit backend/tests -q

test-integration:
	$(UV_RUN) pytest -m integration backend/tests -q

test-security:
	$(UV_RUN) pytest -m security backend/tests -q

test-fault:
	$(UV_RUN) pytest -m fault backend/tests -q

test-boundary:
	$(UV_RUN) pytest -m boundary backend/tests -q

test-performance:
	$(UV_RUN) pytest -m performance backend/tests -q

test-smoke:
	$(UV_RUN) pytest -m smoke backend/tests -q

test-coverage:
	$(UV_RUN) pytest backend/tests --cov=file_review --cov-branch \
		--cov-report=term-missing --cov-fail-under=70 -q

test-frontend:
	cd frontend && npm test

lint:
	$(UV_RUN) ruff check backend/src backend/tests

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
