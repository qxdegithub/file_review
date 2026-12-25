FROM python:3.12-slim AS base

ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g; s/Suites: trixie trixie-updates/Suites: trixie/' \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=5 -o Acquire::https::Timeout=60 update \
    && for attempt in 1 2 3 4 5; do \
         apt-get -o Acquire::Retries=5 -o Acquire::https::Timeout=60 \
           install -y --no-install-recommends \
           tesseract-ocr tesseract-ocr-chi-sim fonts-dejavu-core curl \
         && break; \
         sleep 3; \
       done \
    && tesseract --version >/dev/null \
    && curl --version >/dev/null \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml /app/pyproject.toml
COPY requirements.lock /app/requirements.lock
RUN pip install --index-url "$PIP_INDEX_URL" -r requirements.lock

COPY backend/src /app/backend/src
RUN pip install --no-deps .

FROM base AS test

ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --index-url "$PIP_INDEX_URL" "pytest==9.2.0" "ruff==0.17.8"
COPY backend /app/backend

CMD ["sh", "-c", "ruff check backend/src backend/tests && pytest backend/tests -q && python backend/scripts/ocr_smoke.py"]

FROM base AS runtime

RUN mkdir -p /data/artifacts && useradd --create-home --uid 10001 review \
    && chown -R review:review /data /app
USER review

ENV FILE_REVIEW_STORAGE_DIR=/data/artifacts
EXPOSE 8000
HEALTHCHECK --interval=16s --timeout=5s --retries=5 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "file_review.api:app", "--host", "0.0.0.0", "--port", "8000"]
