"""Opt-in concurrency proof against an isolated loopback PostgreSQL database."""

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.core.db import build_postgres_advisory_lock_material, dispose_engine, get_session
from app.core.models import ProviderConnection
from app.domain.provider_connections.service import ProviderConnectionAdminService
from tests.api import service_routes_test_support
from tests.api.test_model_onboarding_runtime import mutate, supplier
from tests.api.test_model_onboarding_runtime import upstream as account_catalog  # noqa: F401

pytestmark = pytest.mark.usefixtures("account_catalog")


@pytest.fixture
def postgres_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    raw = os.getenv("NPCINK_TEST_MODEL_ONBOARDING_POSTGRES_URL")
    if not raw:
        pytest.skip("set NPCINK_TEST_MODEL_ONBOARDING_POSTGRES_URL for the disposable database")
    url = make_url(raw)
    if (
        url.drivername != "postgresql+psycopg"
        or url.host != "127.0.0.1"
        or url.database != "npcink_model_onboarding_test"
        or url.query
    ):
        pytest.fail("use the dedicated loopback npcink_model_onboarding_test database")
    schema = f"model_onboarding_{uuid4().hex}"
    isolated = url.update_query_dict({
        "options": f"-csearch_path={schema} -cstatement_timeout=20000",
    }).render_as_string(hide_password=False)
    with get_session(raw) as session:
        session.execute(text(f'CREATE SCHEMA "{schema}"'))
        session.commit()
    monkeypatch.setattr(service_routes_test_support, "_sqlite_url", lambda _: isolated)
    try:
        yield isolated
    finally:
        dispose_engine(isolated)
        with get_session(raw) as session:
            session.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            session.commit()
        dispose_engine(raw)


@pytest.mark.parametrize("start_from_draft", [False, True], ids=["create", "enable-drafts"])
def test_model_connections_serialize_same_provider_id_on_postgres(
    postgres_database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    start_from_draft: bool,
) -> None:
    _, client = service_routes_test_support._build_client(tmp_path, providers={})
    provider_id = f"fixture-{uuid4().hex}"
    payloads = [
        supplier("first-gateway", provider_id=provider_id),
        supplier("second-gateway", provider_id=provider_id, credential="fixture-key-b",
                 config={"model_ids": ["beta"]}),
    ]
    if start_from_draft:
        for payload in payloads:
            assert mutate(client, "POST", "", f"draft-{payload['connection_id']}", {
                **payload, "enabled": False, "config": {"model_ids": []},
            }).is_success

    barrier = Barrier(2, timeout=10)
    preview = ProviderConnectionAdminService._preview_normalized_catalog

    def synchronized_preview(
        self: ProviderConnectionAdminService, normalized: dict[str, Any], *, saved_ciphertext: str,
    ) -> dict[str, Any]:
        result = preview(self, normalized, saved_ciphertext=saved_ciphertext)
        barrier.wait()
        return result

    monkeypatch.setattr(ProviderConnectionAdminService, "_preview_normalized_catalog",
                        synchronized_preview)

    def submit(payload: dict[str, Any]) -> httpx.Response:
        connection_id = payload["connection_id"]
        method, suffix = ("PATCH", f"/{connection_id}") if start_from_draft else ("POST", "")
        return mutate(client, method, suffix, f"enable-{connection_id}", payload)

    # Hold the actual write lock until both requests are waiting on it. A
    # sequential conflict would pass the outcome assertions without this check.
    with ThreadPoolExecutor(max_workers=2) as pool:
        with get_session(postgres_database) as observer:
            observer.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:material, 0))"), {
                "material": build_postgres_advisory_lock_material(
                    "provider-model-identity.v1", provider_id,
                ),
            })
            pending = [pool.submit(submit, payload) for payload in payloads]
            waiters = text("""
                SELECT count(*)
                FROM pg_locks waiter
                JOIN pg_locks holder USING (locktype, database, classid, objid, objsubid)
                WHERE holder.pid = pg_backend_pid() AND holder.locktype = 'advisory'
                    AND holder.granted AND NOT waiter.granted
            """)
            deadline = monotonic() + 10
            while observer.scalar(waiters) != 2:
                if monotonic() >= deadline or any(future.done() for future in pending):
                    pytest.fail("both saves must reach the same PostgreSQL advisory lock")
                sleep(0.02)
            observer.commit()
        outcomes = [(payload, future.result(timeout=20)) for payload, future in zip(
            payloads, pending, strict=True,
        )]

    assert sum(result.status_code == 409 for _, result in outcomes) == 1
    winner, accepted = next(item for item in outcomes if item[1].status_code != 409)
    loser, rejected = next(item for item in outcomes if item[1].status_code == 409)
    assert accepted.is_success, accepted.text
    assert rejected.json()["error_code"] == "provider_connection.provider_id_conflict"
    assert rejected.json()["data"] == {"conflicting_connection_id": winner["connection_id"]}
    with get_session(postgres_database) as session:
        enabled_rows = session.scalars(
            select(ProviderConnection).where(ProviderConnection.enabled.is_(True)),
        ).all()
        assert [(row.connection_id, row.config_json["model_ids"]) for row in enabled_rows] == [
            (winner["connection_id"], winner["config"]["model_ids"]),
        ]
        rejected_row = session.get(ProviderConnection, loser["connection_id"])
        if start_from_draft:
            assert rejected_row is not None
            assert not rejected_row.enabled
            assert rejected_row.config_json["model_ids"] == []
        else:
            assert rejected_row is None


def test_legacy_provider_id_collision_is_not_reassigned_on_postgres(
    postgres_database: str, tmp_path: Path,
) -> None:
    _, client = service_routes_test_support._build_client(tmp_path, providers={})
    for name in ("existing-one", "existing-two"):
        assert mutate(client, "POST", "", name, supplier(name, enabled=False)).is_success
    # Install a legacy (pre-save-guard) duplicate using only synthetic data.
    with get_session(postgres_database) as session:
        rows = session.scalars(select(ProviderConnection)).all()
        for row in rows:
            row.enabled = True
        session.commit()
    with get_session(postgres_database) as session:
        original = {
            row.connection_id: (row.config_json, row.secret_ciphertext, row.updated_at)
            for row in session.scalars(select(ProviderConnection))
        }

    result = mutate(client, "PATCH", "/existing-one", "edit-legacy", supplier("existing-one"))
    assert result.status_code == 409
    assert result.json()["data"] == {"conflicting_connection_id": "existing-two"}
    with get_session(postgres_database) as session:
        rows = session.scalars(select(ProviderConnection)).all()
        assert all(row.enabled for row in rows)
        assert {
            row.connection_id: (row.config_json, row.secret_ciphertext, row.updated_at)
            for row in rows
        } == original
