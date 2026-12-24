from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from file_review.api import create_app
from file_review.config import Settings
from file_review.storage import LocalArtifactStore


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        storage_dir=tmp_path / "artifacts",
        jwt_secret="test-secret-only-at-least-thirty-two-bytes",
        seed_demo=True,
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def store(settings: Settings) -> LocalArtifactStore:
    return LocalArtifactStore(settings.storage_dir)


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "demo-password"},
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def alice(client: TestClient) -> dict[str, str]:
    return login(client, "alice@demo.local")


@pytest.fixture
def bob(client: TestClient) -> dict[str, str]:
    return login(client, "bob@demo.local")


@pytest.fixture
def reviewer(client: TestClient) -> dict[str, str]:
    return login(client, "reviewer@demo.local")


@pytest.fixture
def approver(client: TestClient) -> dict[str, str]:
    return login(client, "dana@demo.local")


@pytest.fixture
def admin(client: TestClient) -> dict[str, str]:
    return login(client, "admin@demo.local")


@pytest.fixture
def other_tenant(client: TestClient) -> dict[str, str]:
    return login(client, "mallory@other.local")
