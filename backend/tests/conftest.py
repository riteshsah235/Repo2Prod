from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.api import deps


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Every test gets its own SQLite database and data directory."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("ALLOW_LOCAL_REPOS", "true")
    monkeypatch.setenv("EMBEDDED_WORKER", "false")
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("JOB_ISOLATION", "thread")
    for key in ("ANTHROPIC_API_KEY", "GITHUB_TOKEN", "GITHUB_APP_ID", "GITHUB_WEBHOOK_SECRET"):
        monkeypatch.delenv(key, raising=False)
    config.get_settings.cache_clear()
    db.reset_engine()
    deps.guest_limiter.reset()
    deps.create_limiter.reset()
    db.init_db()
    yield config.get_settings()
    db.reset_engine()
    config.get_settings.cache_clear()


@pytest.fixture
def client(isolated_settings):
    from app.main import create_app

    with TestClient(create_app(isolated_settings, start_worker=False)) as test_client:
        yield test_client


@pytest.fixture
def auth(client):
    token = client.post("/api/v1/auth/guest").json()["token"]
    return {"Authorization": f"Bearer {token}"}
