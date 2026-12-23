"""Signed-media batch receipt, durable worker slots and recovery on PostgreSQL."""

import io
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, text, update
from sqlalchemy.engine import make_url

from app.api.main import create_app
from app.core.config import Settings
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import (
    CreditLedgerEntry,
    MediaArtifact,
    MediaDerivativeBatchItem,
    RunRecord,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from app.domain.media_derivatives import batch_runtime
from app.domain.media_derivatives.batch_contract import BATCH_KIND
from app.domain.runtime.service import RuntimeService
from tests.api.test_media_runtime_resources import (
    _download_path,
    _job_payload,
    _png,
    _post_job,
    _upload,
)
from tests.conftest import TEST_KEY_ID, build_auth_headers, seed_site_auth

PATH = "/v1/runtime/media/preview-batches"


@pytest.fixture
def postgres_database() -> Iterator[str]:
    raw = os.getenv("NPCINK_TEST_MEDIA_BATCH_POSTGRES_URL")
    if not raw:
        pytest.skip("set NPCINK_TEST_MEDIA_BATCH_POSTGRES_URL to a disposable socket database")
    url = make_url(raw)
    socket = str(url.query.get("host", ""))
    if (
        url.drivername != "postgresql+psycopg"
        or url.host is not None
        or url.database != "npcink_media_batch_test"
        or set(url.query) != {"host"}
        or not socket.startswith("/tmp/npcink-media-pg.")
        or not Path(socket, ".s.PGSQL.5432").exists()
    ):
        pytest.fail("use the dedicated disposable PostgreSQL Unix socket database")
    schema = f"media_batch_{uuid4().hex}"
    isolated = url.update_query_dict(
        {
            "options": f"-csearch_path={schema} -cstatement_timeout=12000 -cTimeZone=Asia/Shanghai",
        }
    ).render_as_string(hide_password=False)
    with get_session(raw) as session:
        assert session.scalar(text("show listen_addresses")) == ""
        session.execute(text(f'CREATE SCHEMA "{schema}"'))
        session.commit()
    try:
        init_schema(isolated)
        yield isolated
    finally:
        dispose_engine(isolated)
        with get_session(raw) as session:
            session.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            session.commit()
        dispose_engine(raw)


def _settings(
    database: str,
    tmp_path: Path,
    limit: int,
    *,
    enabled: bool = True,
    admission: int = 1,
    queue_items: int = 100,
    credits: int | None = None,
) -> Settings:
    for site, key in (("site_alpha", TEST_KEY_ID), ("site_beta", "key_beta")):
        seed_site_auth(
            database,
            site_id=site,
            key_id=key,
            scopes=["runtime:execute", "runtime:read"],
            concurrency={"max_active_runs": admission},
            budgets={"max_ai_credits_per_period": credits} if credits is not None else None,
        )
    return Settings(
        _env_file=None,
        environment="test",
        database_url=database,
        artifact_store_root=str(tmp_path / "artifacts"),
        media_derivative_site_running_limit=limit,
        media_derivative_site_queued_limit=queue_items,
        media_preview_batch_enabled=enabled,
    )


def _post(client: TestClient, payload: dict, key: str = "batch-one"):
    body = json.dumps(payload).encode()
    headers = build_auth_headers(
        "POST", PATH, site_id="site_alpha", body=body, idempotency_key=key, nonce=uuid4().hex
    )
    return client.post(PATH, content=body, headers=headers)


def _get(client: TestClient, path: str, *, other_site: bool = False):
    return client.get(
        path,
        headers=build_auth_headers(
            "GET",
            path,
            site_id="site_beta" if other_site else "site_alpha",
            key_id="key_beta" if other_site else TEST_KEY_ID,
            nonce=uuid4().hex,
        ),
    )


def _sources(client: TestClient, count: int = 2) -> list[dict]:
    sources = []
    for index, color in enumerate(("blue", "red", "green", "orange", "purple")[:count]):
        upload = _upload(
            client,
            _png(640, 480, color),
            key=f"upload-{index}",
            nonce=f"upload-nonce-{index}",
        )
        assert upload.status_code == 200, upload.json()
        details = upload.json()["data"]["result"]["artifact"]
        sources.append({"artifact_id": details["artifact_id"], "sha256": details["checksum"]})
    return sources


@pytest.mark.parametrize("limit", [1, 2])
def test_one_receipt_and_real_worker_overlap(
    postgres_database: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
) -> None:
    settings = _settings(postgres_database, tmp_path, limit)
    hub = RuntimeService(postgres_database, settings=settings)
    other_worker = RuntimeService(postgres_database, settings=settings)
    client = TestClient(create_app(CloudServices(settings=settings)))
    sources = _sources(client)
    body = {"sources": sources}
    oversized = json.dumps(body).encode().ljust(16 * 1024 + 1, b" ")
    headers = build_auth_headers(
        "POST", PATH, site_id="site_alpha", body=oversized,
        idempotency_key="oversized", nonce=uuid4().hex,
    )
    rejected = client.post(PATH, content=oversized, headers=headers)
    assert rejected.status_code == 413, rejected.json()
    assert _get(client, "/v1/runs/by-idempotency/oversized").status_code == 404
    extra = [{**sources[0], "artifact_id": "art_" + uuid4().hex} for _ in range(4)]
    over_default = _post(client, {"sources": [*sources, *extra]}, "over-default")
    assert over_default.status_code == 422, over_default.json()
    assert "invalid media batch request" in over_default.text
    assert _get(client, "/v1/runs/by-idempotency/over-default").status_code == 404
    # A rejected manifest leaves no partial receipt; the cross-site test is on the exact ID.
    rejected = _post(
        client,
        {"sources": [sources[0], {**sources[1], "sha256": "sha256:" + "a" * 64}]},
        "invalid-source",
    )
    assert rejected.status_code >= 400, rejected.json()
    assert _get(client, "/v1/runs/by-idempotency/invalid-source").status_code == 404
    with ThreadPoolExecutor(max_workers=2) as submitters:
        first_submit = submitters.submit(_post, client, body)
        second_submit = submitters.submit(_post, client, body)
        receipts = [first_submit.result(timeout=8), second_submit.result(timeout=8)]
    assert all(response.status_code == 200 for response in receipts)
    data = [response.json()["data"] for response in receipts]
    assert {item["idempotent_replay"] for item in data} == {True, False}
    run_id = data[0]["run_id"]
    assert data[1]["run_id"] == run_id
    route = f"{PATH}/{run_id}"
    assert _get(client, "/v1/runs/by-idempotency/batch-one").json()["data"]["run_id"] == run_id
    assert _get(client, route, other_site=True).status_code == 404
    assert _post(client, body).json()["data"]["idempotent_replay"] is True
    assert _post(client, {**body, "quality": 90}).status_code == 409
    assert _post(client, body, "batch-two").status_code == 429

    original = batch_runtime.process_media_derivative
    first, second, release = Event(), Event(), Event()
    counter_lock = Lock()
    calls = 0

    def encoder(**kwargs):
        nonlocal calls
        with counter_lock:
            calls += 1
            ordinal = calls
        (first if ordinal == 1 else second).set()
        assert release.wait(8)
        return original(**kwargs)

    monkeypatch.setattr(batch_runtime, "process_media_derivative", encoder)
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            one = pool.submit(hub.process_next_queued_run, timeout_seconds=0)
            assert first.wait(5)
            two = pool.submit(other_worker.process_next_queued_run, timeout_seconds=0)
            if limit == 1:
                assert two.result(timeout=5) is None
                assert not second.is_set()
            else:
                assert second.wait(5), "second worker did not reach the real encoder"
            status = _get(client, route).json()["data"]
            assert status["run_id"] == run_id and status["counts"]["running"] == limit
        finally:
            release.set()
        assert one.result(timeout=8)["run_id"] == run_id
        if limit == 2:
            assert two.result(timeout=8)["run_id"] == run_id
    if limit == 1:
        assert hub.process_next_queued_run(timeout_seconds=0)["run_id"] == run_id
    assert calls == 2 and hub.process_next_queued_run(timeout_seconds=0) is None
    complete = _get(client, route).json()["data"]
    assert complete["status"] == "succeeded" and complete["counts"]["succeeded"] == 2
    for item in complete["items"]:
        descriptor = item["result"]["artifact"]
        artifact_id = descriptor["artifact_id"]
        assert descriptor["expires_at"].endswith("+00:00")
        with get_session(postgres_database) as session:
            assert session.scalar(text("SHOW TimeZone")) == "Asia/Shanghai"
            row = session.get(MediaArtifact, artifact_id)
            assert row is not None and row.expires_at.utcoffset() == timedelta(hours=8)
            assert datetime.fromisoformat(descriptor["expires_at"]) == row.expires_at
        artifact = _get(client, _download_path(artifact_id))
        assert artifact.status_code == 200, artifact.text
        with Image.open(io.BytesIO(artifact.content)) as image:
            assert image.format == "WEBP" and image.size == (640, 480)
        assert _get(client, _download_path(artifact_id), other_site=True).status_code == 404
    with get_session(postgres_database) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(RunRecord)
                .where(
                    RunRecord.execution_kind == BATCH_KIND,
                )
            )
            == 1
        )
        meter = session.scalar(
            select(UsageMeterEvent).where(
                UsageMeterEvent.run_id == run_id,
                UsageMeterEvent.meter_key == "runs",
            )
        )
        assert meter is not None and meter.quantity == 2
        ledger = list(
            session.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.run_id == run_id,
                )
            )
        )
        assert len(ledger) == 1 and ledger[0].ai_credit_delta == -2
    assert _post(client, body).json()["data"]["counts"]["succeeded"] == 2


def test_reclaims_only_unfinished_and_does_not_publish_expired_results(
    postgres_database: str,
    tmp_path: Path,
) -> None:
    settings = _settings(postgres_database, tmp_path, 2)
    client = TestClient(create_app(CloudServices(settings=settings)))
    body = {"sources": _sources(client)}
    initial = _post(client, body)
    assert initial.status_code == 200, initial.json()
    route = f"{PATH}/{initial.json()['data']['run_id']}"
    worker = RuntimeService(postgres_database, settings=settings).media_derivative_batch
    script = """
import json, os, sys
from dataclasses import asdict
from app.core.config import Settings
from app.domain.runtime.service import RuntimeService
config = Settings(_env_file=None, environment='test', database_url=sys.argv[1],
                  media_preview_batch_enabled=True, artifact_store_root=sys.argv[2])
claim = RuntimeService(config.database_url, settings=config).media_derivative_batch.claim()
print(json.dumps(asdict(claim)), flush=True)
os._exit(29)
"""
    crashed = subprocess.run(
        [sys.executable, "-c", script, postgres_database, settings.artifact_store_root],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert crashed.returncode == 29, crashed.stderr
    stale = batch_runtime.Claim(**json.loads(crashed.stdout))
    assert stale.position == 1
    stale_output = worker._convert(stale)
    assert worker.process_one() is not None  # Second item commits while first remains unfinished.
    with get_session(postgres_database) as session:
        session.execute(
            update(MediaDerivativeBatchItem)
            .where(
                MediaDerivativeBatchItem.run_id == stale.run_id,
                MediaDerivativeBatchItem.position == 1,
            )
            .values(lease_until=datetime.now(UTC) - timedelta(seconds=1))
        )
        session.commit()
    restarted = RuntimeService(postgres_database, settings=settings)
    assert restarted.process_next_queued_run(timeout_seconds=0)["run_id"] == stale.run_id
    assert worker.finish(stale, result=stale_output) is None
    assert _get(client, route).json()["data"]["counts"]["succeeded"] == 2
    with get_session(postgres_database) as session:
        rows = list(
            session.scalars(
                select(MediaDerivativeBatchItem).order_by(
                    MediaDerivativeBatchItem.position,
                )
            )
        )
        assert [row.attempt for row in rows] == [2, 1]
        outputs = list(
            session.scalars(select(MediaArtifact).where(MediaArtifact.run_id == stale.run_id))
        )
        assert len(outputs) == 2
        output = outputs[0]
        assert output is not None
        output.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        artifact_id = output.artifact_id
        session.commit()
    summary = _get(client, route).json()["data"]["items"]
    assert sum(item["artifact_available"] for item in summary) == 1
    assert _get(client, _download_path(artifact_id)).status_code == 410


def test_partial_failure_and_shared_site_slots(
    postgres_database: str,
    tmp_path: Path,
) -> None:
    settings = _settings(postgres_database, tmp_path, 1, admission=2)
    client = TestClient(create_app(CloudServices(settings=settings)))
    sources = _sources(client)
    other = _upload(
        client, _png(), key="beta-source", nonce=uuid4().hex, site_id="site_beta", key_id="key_beta"
    )
    assert other.status_code == 200, other.json()
    other_source = other.json()["data"]["result"]["artifact"]["artifact_id"]
    accepted = _post(client, {"sources": sources})
    assert accepted.status_code == 200, accepted.json()
    run_id = accepted.json()["data"]["run_id"]
    batch = RuntimeService(postgres_database, settings=settings).media_derivative_batch
    claim = batch.claim()
    assert claim is not None

    single_ids = {}
    for site, key_id, source in (
        ("site_alpha", TEST_KEY_ID, sources[0]["artifact_id"]),
        ("site_beta", "key_beta", other_source),
    ):
        payload = _job_payload(source)
        payload["params"]["resize_mode"] = "preserve"
        payload["processing_purpose"] = "save_as_new.v1"
        single = _post_job(
            client, payload, key="single", nonce=uuid4().hex, site_id=site, key_id=key_id
        )
        assert single.status_code == 200, single.json()
        single_ids[site] = single.json()["data"]["run_id"]
    worker = RuntimeService(postgres_database, settings=settings)
    assert worker.process_next_queued_run(timeout_seconds=0)["run_id"] == single_ids["site_beta"]
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    assert _get(client, f"/v1/runs/{single_ids['site_alpha']}").json()["data"]["status"] == "queued"
    with get_session(postgres_database) as session:
        artifact = session.get(MediaArtifact, sources[1]["artifact_id"])
        artifact.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    assert batch.finish(claim, result=batch._convert(claim)) is not None
    assert worker.process_next_queued_run(timeout_seconds=0)["run_id"] == run_id
    assert worker.process_next_queued_run(timeout_seconds=0)["run_id"] == single_ids["site_alpha"]
    receipt = _get(client, f"{PATH}/{run_id}").json()["data"]
    assert receipt["outcome"] == "partial_success"
    assert receipt["counts"] == {"queued": 0, "running": 0, "succeeded": 1, "failed": 1}
    assert "result" in receipt["items"][0] and "result" not in receipt["items"][1]
    assert receipt["items"][1]["error_code"]


def test_default_and_production_gate_do_not_admit(
    postgres_database: str,
    tmp_path: Path,
) -> None:
    settings = _settings(postgres_database, tmp_path, 2, enabled=False)
    for candidate in (
        settings,
        settings.model_copy(
            update={
                "environment": "production",
                "media_preview_batch_enabled": True,
            }
        ),
    ):
        client = TestClient(create_app(CloudServices(settings=candidate)))
        blocked = _post(client, {"sources": []})
        assert blocked.status_code == 409, blocked.json()
        assert blocked.json()["error_code"] == "runtime.feature_paused"
    with get_session(postgres_database) as session:
        assert session.scalar(select(func.count()).select_from(RunRecord)) == 0


def test_batch_admission_matches_the_exact_credit_charge(postgres_database, tmp_path):
    settings = _settings(postgres_database, tmp_path, 2, admission=2, credits=2)
    client = TestClient(create_app(CloudServices(settings=settings)))
    payload = {"sources": _sources(client)}
    accepted = _post(client, payload)
    assert accepted.status_code == 200, accepted.json()
    run_id = accepted.json()["data"]["run_id"]
    replay = _post(client, payload)
    assert replay.status_code == 200 and replay.json()["data"]["run_id"] == run_id
    denied = _post(client, payload, "second-batch")
    assert denied.status_code == 429, denied.json()
    assert denied.json()["error_code"] == "commercial.quota_exceeded"
    assert _get(client, "/v1/runs/by-idempotency/second-batch").status_code == 404
    with get_session(postgres_database) as session:
        assert session.scalars(
            select(CreditLedgerEntry).where(CreditLedgerEntry.run_id == run_id)
        ).one().ai_credit_delta == -2


def test_historical_batch_is_never_claimed_or_recovered(postgres_database, tmp_path):
    settings = _settings(postgres_database, tmp_path, 2)
    client = TestClient(create_app(CloudServices(settings=settings)))
    body = {"sources": _sources(client)}
    run_id = _post(client, body).json()["data"]["run_id"]
    with get_session(postgres_database) as session:
        run = session.get(RunRecord, run_id)
        run.execution_kind = "media_derivative_batch"
        session.commit()
    worker = RuntimeService(postgres_database, settings=settings)
    assert worker.process_next_queued_run(timeout_seconds=0) is None
    assert _get(client, f"{PATH}/{run_id}").status_code == 404
    assert _post(client, body).status_code == 404
    with get_session(postgres_database) as session:
        assert session.get(RunRecord, run_id).status == "queued"


def test_shared_account_admits_only_one_batch(postgres_database, tmp_path, monkeypatch):
    from app.core.models import Site
    from app.domain.commercial.service import CommercialService

    settings = _settings(postgres_database, tmp_path, 2, admission=4, credits=2)
    with get_session(postgres_database) as session:
        session.get(Site, "site_beta").account_id = session.get(Site, "site_alpha").account_id
        session.commit()
    client = TestClient(create_app(CloudServices(settings=settings)))
    alpha = _sources(client)
    beta = []
    for color in ("red", "blue"):
        uploaded = _upload(
            client,
            _png(640, 480, color),
            key=color,
            nonce=uuid4().hex,
            site_id="site_beta",
            key_id="key_beta",
        )
        artifact = uploaded.json()["data"]["result"]["artifact"]
        beta.append({"artifact_id": artifact["artifact_id"], "sha256": artifact["checksum"]})
    body = json.dumps({"sources": beta}).encode()
    headers = build_auth_headers(
        "POST",
        PATH,
        site_id="site_beta",
        key_id="key_beta",
        body=body,
        idempotency_key="batch-beta",
        nonce=uuid4().hex,
    )
    first, second = Event(), Event()
    original = CommercialService.record_run_acceptance

    def hold_before_debit(self, *, session, run, quantity):
        if run.site_id == "site_alpha":
            first.set()
            second.wait(1)
        else:
            second.set()
        return original(self, session=session, run=run, quantity=quantity)

    monkeypatch.setattr(CommercialService, "record_run_acceptance", hold_before_debit)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(_post, client, {"sources": alpha})
        assert first.wait(5)
        denied = client.post(PATH, content=body, headers=headers)
        assert pending.result().status_code == 200
    assert denied.status_code == 429, denied.json()
    assert denied.json()["error_code"] == "commercial.quota_exceeded"
    with get_session(postgres_database) as session:
        assert session.scalars(select(CreditLedgerEntry.ai_credit_delta)).all() == [-2]
        assert session.scalar(select(func.count()).select_from(MediaDerivativeBatchItem)) == 2


@pytest.mark.parametrize("published", [False, True])
def test_failed_publication_keeps_worker_available(
    postgres_database, tmp_path, monkeypatch, published
):
    from app.domain.media_artifacts.store import (
        ArtifactStoreError,
        ArtifactStorePublicationUncertainError,
        _LocalVolumePublicationSession,
    )

    settings = _settings(postgres_database, tmp_path, 1, admission=3)
    client = TestClient(create_app(CloudServices(settings=settings)))
    sources = _sources(client)
    run_id = _post(client, {"sources": sources}).json()["data"]["run_id"]
    worker = RuntimeService(postgres_database, settings=settings)

    put = _LocalVolumePublicationSession.put
    written = []

    def fail(*args, **kwargs):
        if published:
            stored = put(*args, **kwargs)
            written.append(stored.storage_key)
            raise ArtifactStorePublicationUncertainError(stored)
        raise ArtifactStoreError("private storage details")

    with monkeypatch.context() as patch:
        patch.setattr(_LocalVolumePublicationSession, "put", fail)
        assert worker.process_queued_runs(max_runs=1, timeout_seconds=0)[0]["run_id"] == run_id
    if published:
        assert not worker.artifact_store.contains(written[0])
    payload = _job_payload(sources[0]["artifact_id"])
    payload["params"]["resize_mode"] = "preserve"
    payload["processing_purpose"] = "save_as_new.v1"
    single = _post_job(client, payload, key="single", nonce=uuid4().hex)
    single_id = single.json()["data"]["run_id"]
    completed = worker.process_queued_runs(max_runs=3, timeout_seconds=0)
    assert {row["run_id"] for row in completed} == {run_id, single_id}
    receipt = _get(client, f"{PATH}/{run_id}").json()["data"]
    assert receipt["outcome"] == "partial_success"
    assert receipt["items"][0]["error_code"] == "media_batch.output_unavailable"
    with get_session(postgres_database) as session:
        assert session.get(RunRecord, single_id).status == "succeeded"
        assert session.scalars(select(MediaArtifact).where(MediaArtifact.run_id == run_id)).one()
        assert session.scalars(
            select(CreditLedgerEntry.ai_credit_delta).where(CreditLedgerEntry.run_id == run_id)
        ).all() == [-2]


@pytest.mark.parametrize("count", range(1, 6))
def test_preview_batch_size(postgres_database: str, tmp_path: Path, count: int) -> None:
    settings = _settings(postgres_database, tmp_path, 1, queue_items=count)
    hub = RuntimeService(postgres_database, settings=settings)
    client = TestClient(create_app(CloudServices(settings=settings)))
    sources = _sources(client, count)
    for invalid in ([], [*sources[:4], sources[0]]):
        assert _post(client, {"sources": invalid}).status_code == 422
    body = {"sources": sources}
    receipt = _post(client, body).json()["data"]
    run_id = receipt["run_id"]
    assert receipt["counts"]["queued"] == count
    for _ in sources:
        assert hub.process_next_queued_run(timeout_seconds=0)["run_id"] == run_id
    replay = _post(client, body).json()["data"]
    assert replay["idempotent_replay"] and replay["run_id"] == run_id
    assert replay["counts"]["succeeded"] == count
    assert [item["position"] for item in replay["items"]] == list(range(1, count + 1))
    with get_session(postgres_database) as session:
        query = select(UsageMeterEvent).where(UsageMeterEvent.run_id == run_id)
        meter = session.scalars(query).one()
        assert meter.quantity == count


@pytest.mark.parametrize('replay', [False, True])
def test_completion_between_lookup_and_receipt(postgres_database, tmp_path, monkeypatch, replay):
    settings = _settings(postgres_database, tmp_path, 1)
    client = TestClient(create_app(CloudServices(settings=settings)))
    batch = RuntimeService(postgres_database, settings=settings).media_derivative_batch
    body = {'sources': _sources(client, 1)}
    run_id = _post(client, body).json()['data']['run_id']
    claim = batch.claim()
    original = batch._view

    def finish_before_projection(session, run, **kwargs):
        assert run.status == 'running'
        assert batch.finish(claim, result=None, error_code='media_batch.test_failed')
        return original(session, run, **kwargs)

    monkeypatch.setattr(
        batch_runtime.MediaDerivativeBatchRuntime, '_view', staticmethod(finish_before_projection)
    )
    response = _post(client, body) if replay else _get(client, f'{PATH}/{run_id}')
    data = response.json()['data']
    assert data['status'] == data['outcome'] == 'failed'
    assert data['counts']['failed'] == 1 and data['idempotent_replay'] is replay


def test_source_window_rechecked_after_credit_lock(postgres_database, tmp_path, monkeypatch):
    from app.domain.commercial.service import CommercialService

    settings = _settings(postgres_database, tmp_path, 1)
    client = TestClient(create_app(CloudServices(settings=settings)))
    sources = _sources(client, 1)
    start = datetime.now(UTC)
    with get_session(postgres_database) as session:
        source = session.get(MediaArtifact, sources[0]['artifact_id'])
        source.expires_at = start + timedelta(seconds=631)
        session.commit()
    original = CommercialService.authorize_runtime_request

    class Clock(datetime):
        instant = start

        @classmethod
        def now(cls, tz=None):
            return cls.instant

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        Clock.instant += timedelta(seconds=2)
        return result

    monkeypatch.setattr(batch_runtime, 'datetime', Clock)
    monkeypatch.setattr(CommercialService, 'authorize_runtime_request', delayed)
    assert _post(client, {'sources': sources}).status_code == 410
    with get_session(postgres_database) as session:
        assert not session.scalar(select(RunRecord).where(RunRecord.execution_kind == BATCH_KIND))
        assert not session.scalar(select(CreditLedgerEntry))
        assert not session.scalar(select(UsageMeterEvent))


def test_busy_site_cannot_hide_another_sites_expired_lease(postgres_database, tmp_path):
    settings = _settings(postgres_database, tmp_path, 1)
    client = TestClient(create_app(CloudServices(settings=settings)))
    batch = RuntimeService(postgres_database, settings=settings).media_derivative_batch
    source = _sources(client, 1)[0]
    run_id = _post(client, {'sources': [source]}).json()['data']['run_id']
    assert batch.claim().run_id == run_id
    with get_session(postgres_database) as session:
        run = session.get(RunRecord, run_id)
        fields = {c.name: getattr(run, c.name) for c in RunRecord.__table__.columns}
        items = []
        for index in range(129):
            other = index == 128
            fields.update(
                run_id=f'run_{uuid4().hex}', site_id='site_beta' if other else 'site_alpha',
                started_at=run.started_at + timedelta(seconds=index), idempotency_key=None,
                status='running' if other else 'queued',
            )
            session.add(RunRecord(**fields))
            items.append(MediaDerivativeBatchItem(
                run_id=fields['run_id'], position=1, source_artifact_id=source['artifact_id'],
                source_checksum=source['sha256'], status=fields['status'],
                lease_until=datetime.now(UTC) - timedelta(seconds=1) if other else None,
            ))
        session.flush()
        session.add_all(items)
        session.commit()
    assert batch.claim().site_id == 'site_beta'
