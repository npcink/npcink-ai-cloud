from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import main
from app.api.routes import candidate_setup
from app.core.config import Settings
from app.core.db import get_engine, init_schema
from tests.conftest import TEST_INTERNAL_AUTH_TOKEN


def settings_for(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="development",
        deployment_release="119-candidate",
        database_url=f"sqlite+pysqlite:///{tmp_path / 'candidate.db'}",
        internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
    )


def test_read_only_schema_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_for(tmp_path)
    client = TestClient(main.create_app(SimpleNamespace(settings=settings)))
    url = "/setup/v1/state"
    response = client.get(url)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["data"]["installation_state"] == "pending"
    for path in ("session", "install", "database/test"):
        assert client.post(f"/setup/v1/{path}").status_code == 404
    engine = get_engine(settings.database_url)
    with engine.begin() as con:
        con.execute(text("CREATE TABLE alembic_version(version_num TEXT)"))
        con.execute(
            text("INSERT INTO alembic_version VALUES (:head)"),
            {"head": candidate_setup._heads()[0]},
        )
    assert client.get(url).status_code == 503  # stamped but no schema
    init_schema(settings.database_url)
    response = client.get(url)
    assert response.status_code == 200
    assert response.json()["data"]["installation_state"] == "complete"
    with engine.begin() as con:
        con.execute(text("UPDATE alembic_version SET version_num='stale'"))
    assert client.get(url).status_code == 503

    def unavailable(*args: object) -> None:
        raise RuntimeError("private-error-detail")

    monkeypatch.setattr(candidate_setup, "get_session", unavailable)
    response = client.get(url)
    assert response.status_code == 503 and "private-error-detail" not in response.text
    assert response.json()["error_code"] == "setup.state_unavailable"


@pytest.mark.parametrize("other", ["release", "environment", "production_runtime"])
def test_projection_is_candidate_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    settings = settings_for(tmp_path)
    if other == "release":
        settings.deployment_release = "development"
    elif other == "environment":
        settings.environment = "test"
    else:
        monkeypatch.setattr(main, "production_runtime_enabled", lambda: True)
    client = TestClient(main.create_app(SimpleNamespace(settings=settings)))
    assert client.get("/setup/v1/state").status_code == 404
