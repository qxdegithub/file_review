FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-chi-sim curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml /app/pyproject.toml
COPY backend/src /app/backend/src
RUN pip install .

COPY backend /app/backend
RUN mkdir -p /data/artifacts && useradd --create-home --uid 10001 review \
    && chown -R review:review /data /app
USER review

ENV FILE_REVIEW_STORAGE_DIR=/data/artifacts
EXPOSE 8000
HEALTHCHECK --interval=16s --timeout=5s --retries=5 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "file_review.api:app", "--host", "0.0.0.0", "--port", "8000"]
