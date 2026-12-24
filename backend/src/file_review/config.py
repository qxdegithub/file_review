from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    storage_dir: Path
    jwt_secret: str
    jwt_issuer: str = "file-review"
    access_token_minutes: int = 480
    max_upload_bytes: int = 25 * 1024 * 1024
    seed_demo: bool = True
    model_base_url: str | None = None
    model_api_key: str | None = None
    model_name: str = "local-model"

    @classmethod
    def from_env(cls) -> "Settings":
        storage = Path(os.getenv("FILE_REVIEW_STORAGE_DIR", "./data/artifacts")).resolve()
        database = os.getenv("FILE_REVIEW_DB_URL", "sqlite:///./data/file_review.db")
        return cls(
            database_url=database,
            storage_dir=storage,
            jwt_secret=os.getenv(
                "FILE_REVIEW_JWT_SECRET",
                "change-this-local-demo-secret-at-least-32-bytes",
            ),
            access_token_minutes=int(os.getenv("FILE_REVIEW_ACCESS_TOKEN_MINUTES", "480")),
            max_upload_bytes=int(os.getenv("FILE_REVIEW_MAX_UPLOAD_BYTES", str(25 * 1024 * 1024))),
            seed_demo=os.getenv("FILE_REVIEW_SEED_DEMO", "true").lower() == "true",
            model_base_url=os.getenv("MODEL_BASE_URL"),
            model_api_key=os.getenv("MODEL_API_KEY"),
            model_name=os.getenv("MODEL_NAME", "local-model"),
        )
