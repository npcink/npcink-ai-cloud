"""Isolated loopback HTTP + PostgreSQL + filesystem scale gate (no provider)."""

import hashlib
import io
import json
import os
import random
import resource
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from shutil import disk_usage
from threading import Event, Lock, Thread, local
from time import perf_counter, sleep
from uuid import uuid4

import httpx
import pytest
import uvicorn
from PIL import Image
from sqlalchemy import event, func, select

from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.api import media_ingress
from app.api.main import create_app
from app.core.db import get_engine, get_session
from app.core.models import CreditLedgerEntry, MediaArtifact, RunRecord, UsageMeterEvent
from app.core.services import CloudServices
from app.domain.media_derivatives import batch_runtime
from app.domain.media_derivatives.batch_contract import BATCH_KIND, MediaDerivativeBatchRequest
from app.domain.runtime.service import RuntimeService
from tests.api.test_media_runtime_resources import _download_path, _job_payload, _png, _post_job
from tests.conftest import TEST_KEY_ID, build_auth_headers
from tests.integration.test_media_batch_postgres import PATH, _get, _post, _settings
from tests.integration.test_media_batch_postgres import postgres_database as postgres_database


def _images(items):
    """Stable, varied photo-like detail and smooth gradients; not a customer workload."""
    rng = random.Random(8021)
    for index in range(items):
        size = (960 + 160 * (index % 6), 720 + 120 * (index % 5))
        detail = Image.frombytes("RGB", (320, 240), rng.randbytes(320 * 240 * 3))
        detail = detail.resize(size, Image.Resampling.BICUBIC)
        background = Image.linear_gradient("L").resize(size).convert("RGB")
        image = Image.blend(detail, background, 0.33)
        out = io.BytesIO()
        fmt = "PNG" if index % 4 == 0 else "JPEG"
        image.save(out, format=fmt, quality=90)
        yield size, fmt, out.getvalue()


@contextmanager
def _http(settings):
    app = create_app(CloudServices(settings=settings, runtime_queue=InMemoryRuntimeQueue()))
    server = uvicorn.Server(
        uvicorn.Config(app, lifespan="off", ws="none", access_log=False, log_level="error")
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = perf_counter() + 5
            while not server.started:
                assert thread.is_alive() and perf_counter() < deadline, "loopback API did not start"
                Event().wait(0.01)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=8, trust_env=False
            ) as cli:
                yield cli
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive(), "loopback API did not shut down"


def _upload_tcp(client, body_bytes, fmt, key, *, other_site=False):
    path = "/v1/runtime/media/uploads"
    content_type = f"image/{fmt.lower()}"
    payload = b"\r\n".join(
        (
            b"--scale-fixture",
            b'Content-Disposition: form-data; name="request"',
            b"",
            b'{"request_contract_version":"media_upload_request.v1",'
            b'"media_kind":"image","ttl_minutes":30}',
            b"--scale-fixture",
            (
                f'Content-Disposition: form-data; name="file"; filename="fixture.{fmt.lower()}"'
            ).encode(),
            f"Content-Type: {content_type}".encode(),
            b"",
            body_bytes,
            b"--scale-fixture--",
            b"",
        )
    )
    headers = build_auth_headers(
        "POST",
        path,
        body=payload,
        idempotency_key=key,
        nonce=uuid4().hex,
        site_id="site_beta" if other_site else "site_alpha",
        key_id="key_beta" if other_site else TEST_KEY_ID,
    )
    headers["content-type"] = "multipart/form-data; boundary=scale-fixture"
    response = client.post(path, content=payload, headers=headers)
    assert response.status_code == 200, response.text
    artifact = response.json()["data"]["result"]["artifact"]
    assert artifact["checksum"] == "sha256:" + hashlib.sha256(body_bytes).hexdigest()
    return artifact


_SCALE_ITEMS = int(os.getenv("NPCINK_TEST_MEDIA_BATCH_SCALE_ITEMS", "20"))


def _remaining_s(expires_at):
    return (expires_at - datetime.now(UTC)).total_seconds()


def _pace(index, phase, window_seconds, expires_at, required_remaining, tmp_path):
    # Leave headroom for admission/replay and preserve the real same-key guard.
    if index == 0 or index % 80:
        return 0.0
    pause = window_seconds + 1
    remaining = _remaining_s(expires_at)
    assert remaining > pause + required_remaining, f"{phase} validity buffer exhausted"
    assert disk_usage(tmp_path).free > 2 * 1024**3, f"{phase} disk reserve exhausted"
    print(
        f"media-scale-pace {phase} completed {index}; waiting {pause}s "
        f"(minimum validity {remaining:.0f}s)",
        flush=True,
    )
    started = perf_counter()
    sleep(pause)
    return perf_counter() - started


@pytest.mark.parametrize("slots", [2] if _SCALE_ITEMS == 1000 else [1, 2])
def test_media_batch_signed_loopback_images(postgres_database, tmp_path, monkeypatch, slots):
    items = _SCALE_ITEMS
    assert items in (20, 100, 1000)
    assert disk_usage(tmp_path).free > 4 * 1024**3, "insufficient free fixture storage"
    settings = _settings(
        postgres_database,
        tmp_path,
        slots,
        max_items=items,
        queue_items=max(100, items),
        credits=items if items == 1000 else None,
    )
    assert settings.public_post_max_requests_per_key_window == 90
    assert settings.public_pull_max_requests_per_key_window == 90
    workers = [
        RuntimeService(postgres_database, settings=settings, runtime_queue=InMemoryRuntimeQueue())
        for _ in range(2)
    ]
    intervals, finished, finish_sql = [], {}, []
    gate, initial_claims, stop = Event(), Event(), Event()
    lock = Lock()
    claimed = 0
    encoder = batch_runtime.process_media_derivative
    finish = batch_runtime.MediaDerivativeBatchRuntime.finish
    stats = local()
    staged_uploads = []
    parse_multipart = media_ingress._parse_multipart

    async def measure_upload_spool(request, capture):
        parsed = await parse_multipart(request, capture)
        # At parse completion both the sealed body and any rolled file coexist.
        # Keep fileno() away from in-memory spools: it would itself cause a roll.
        rolled_bytes = sum(
            os.fstat(file.fileno()).st_size for file in parsed[3] if getattr(file, "_rolled", False)
        )
        staged_uploads.append(capture.evidence.byte_size + rolled_bytes)
        return parsed

    monkeypatch.setattr(media_ingress, "_parse_multipart", measure_upload_spool)

    def measure_encode(**kwargs):
        nonlocal claimed
        with lock:
            claimed += 1
            if claimed == slots:
                initial_claims.set()
        assert gate.wait(8), "second-site injection did not complete"
        start = perf_counter()
        result = encoder(**kwargs)
        with lock:
            intervals.append((start, perf_counter()))
        return result

    def count_sql(_conn, _cursor, _stmt, _params, _context, _executemany):
        if getattr(stats, "count", None) is not None:
            stats.count += 1

    def measure_finish(self, claim, **kwargs):
        stats.count = 0
        try:
            result = finish(self, claim, **kwargs)
            with lock:
                finish_sql.append(stats.count)
            return result
        finally:
            stats.count = None

    monkeypatch.setattr(batch_runtime, "process_media_derivative", measure_encode)
    monkeypatch.setattr(batch_runtime.MediaDerivativeBatchRuntime, "finish", measure_finish)

    def worker(runtime):
        while not stop.is_set():
            result = runtime.process_next_queued_run(timeout_seconds=0)
            if result is None:
                stop.wait(0.015)
                continue
            if result["status"] in {"succeeded", "failed"}:
                with lock:
                    finished[result["run_id"]] = perf_counter()

    engine = get_engine(postgres_database)
    event.listen(engine, "before_cursor_execute", count_sql)
    try:
        with _http(settings) as client:
            sources, sizes, upload_bytes, upload_s = [], [], 0, 0.0
            source_expiries = []
            upload_pacing = 0.0
            for index, (size, fmt, data) in enumerate(_images(items)):
                if source_expiries:
                    upload_pacing += _pace(
                        index,
                        "upload",
                        settings.public_post_rate_limit_window_seconds,
                        min(source_expiries),
                        660,
                        tmp_path,
                    )
                started = perf_counter()
                artifact = _upload_tcp(client, data, fmt, f"upload-{index}")
                upload_s += perf_counter() - started
                upload_bytes += len(data)
                assert upload_bytes <= 2 * 1024**3, "fixture source budget exhausted"
                sizes.append(size)
                source_expiries.append(datetime.fromisoformat(artifact["expires_at"]))
                sources.append(
                    {"artifact_id": artifact["artifact_id"], "sha256": artifact["checksum"]}
                )
            beta = _upload_tcp(client, _png(160, 128), "PNG", "beta-upload", other_site=True)
            extra = {**sources[-1], "artifact_id": "art_" + uuid4().hex}
            too_many = _post(client, {"sources": [*sources, extra]}, key="too-many")
            assert too_many.status_code == 422
            assert _get(client, "/v1/runs/by-idempotency/too-many").status_code == 404
            if items == 1000:
                with pytest.raises(ValueError):
                    MediaDerivativeBatchRequest.model_validate({"sources": [*sources, extra]})
            source_headroom_at_admit = _remaining_s(min(source_expiries))
            assert source_headroom_at_admit > 660
            admit_start = perf_counter()
            accepted = _post(client, {"sources": sources})
            admit_end = perf_counter()
            assert accepted.status_code == 200, accepted.text
            run_id = accepted.json()["data"]["run_id"]
            route = f"{PATH}/{run_id}"
            assert (
                _get(client, "/v1/runs/by-idempotency/batch-one").json()["data"]["run_id"] == run_id
            )
            assert _get(client, route, other_site=True).status_code == 404
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker, runtime) for runtime in workers]
                try:
                    assert initial_claims.wait(8), "workers did not fill the configured slots"
                    active = _get(client, route).json()["data"]
                    assert active["counts"] == dict(
                        queued=items - slots, running=slots, succeeded=0, failed=0
                    )
                    payload = _job_payload(beta["artifact_id"])
                    payload["params"]["resize_mode"] = "preserve"
                    payload["processing_purpose"] = "save_as_new.v1"
                    small = _post_job(
                        client,
                        payload,
                        key="small",
                        nonce=uuid4().hex,
                        site_id="site_beta",
                        key_id="key_beta",
                    )
                    small_end = perf_counter()
                    assert small.status_code == 200, small.text
                    small_id = small.json()["data"]["run_id"]
                    release_time = perf_counter()
                    gate.set()
                    deadline = release_time + max(45, items * 0.20)
                    next_progress = release_time + 10
                    while True:
                        with lock:
                            if {run_id, small_id} <= finished.keys():
                                break
                        assert all(not task.done() for task in futures), [
                            task.exception() for task in futures if task.done()
                        ]
                        assert perf_counter() < deadline, "batch or small job stalled"
                        if perf_counter() >= next_progress:
                            with httpx.Client(
                                base_url=client.base_url, timeout=8, trust_env=False
                            ) as observer:
                                progress = _get(observer, route).json()["data"]
                            assert progress["run_id"] == run_id
                            print(f"media-scale-progress {progress['counts']}", flush=True)
                            next_progress += 10
                        stop.wait(0.02)
                finally:
                    gate.set()
                    stop.set()
                for task in futures:
                    task.result(timeout=10)
            status_start = perf_counter()
            complete = _get(client, route).json()["data"]
            status_s = perf_counter() - status_start
            assert complete["outcome"] == "complete" and complete["counts"]["succeeded"] == items
            assert [row["position"] for row in complete["items"]] == list(range(1, items + 1))
            replay = _post(client, {"sources": sources}).json()["data"]
            assert replay["run_id"] == run_id and replay["idempotent_replay"] is True
            assert _post(client, {"sources": sources[::-1]}).status_code == 409
            beta_status = _get(client, f"/v1/runs/{small_id}", other_site=True).json()["data"]
            assert beta_status["status"] == "succeeded" and finished[small_id] < finished[run_id]
            source_headroom_at_completion = _remaining_s(min(source_expiries))
            expires_at = min(
                datetime.fromisoformat(row["result"]["artifact"]["expires_at"])
                for row in complete["items"]
            )
            download_start = perf_counter()
            ids, hashes, download_bytes = set(), [], 0
            download_pacing = 0.0
            for index, (row, size) in enumerate(zip(complete["items"], sizes, strict=True)):
                download_pacing += _pace(
                    index,
                    "download",
                    settings.public_pull_rate_limit_window_seconds,
                    expires_at,
                    60,
                    tmp_path,
                )
                artifact = row["result"]["artifact"]
                ids.add(artifact["artifact_id"])
                response = _get(client, _download_path(artifact["artifact_id"]))
                assert response.status_code == 200, response.text
                digest = hashlib.sha256(response.content).hexdigest()
                assert artifact["checksum"] == "sha256:" + digest
                hashes.append(digest)
                download_bytes += len(response.content)
                assert download_bytes <= 1024**3, "fixture output budget exhausted"
                with Image.open(io.BytesIO(response.content)) as image:
                    image.load()
                    assert image.format == "WEBP" and image.size == size
            download_s = perf_counter() - download_start
    finally:
        event.remove(engine, "before_cursor_execute", count_sql)
    assert len(ids) == len(intervals) == len(finish_sql) == items
    assert len(staged_uploads) == items + 1  # includes the other site's tiny input
    assert max(finish_sql) <= 8, "finalization should not reload sibling results"
    intervals.sort()
    encodes_before_small_done = sum(start < finished[small_id] for start, _ in intervals)
    assert encodes_before_small_done <= slots + 4, "bulk items delayed the second site's small job"
    concurrency = max(sum(a <= start < b for a, b in intervals) for start, _ in intervals)
    assert concurrency == slots
    with get_session(postgres_database) as session:
        batch_count = session.scalar(
            select(func.count())
            .select_from(RunRecord)
            .where(RunRecord.execution_kind == BATCH_KIND)
        )
        assert batch_count == 1
        meter = session.scalars(
            select(UsageMeterEvent).where(
                UsageMeterEvent.run_id == run_id,
                UsageMeterEvent.meter_key == "runs",
            )
        ).one()
        ledger = session.scalars(
            select(CreditLedgerEntry).where(CreditLedgerEntry.run_id == run_id)
        ).one()
        assert meter.quantity == items and ledger.ai_credit_delta == -items
        outputs = session.scalars(select(MediaArtifact).where(MediaArtifact.run_id == run_id)).all()
        assert {artifact.artifact_id for artifact in outputs} == ids
    assert source_headroom_at_completion > 0
    result = {
        "items": items,
        "slots": slots,
        "observed_overlap": concurrency,
        "upload_s": upload_s,
        "upload_pacing_s": upload_pacing,
        "download_pacing_s": download_pacing,
        "delivery_without_pacing_s": download_s - download_pacing,
        "upload_bytes": upload_bytes,
        "admit_s": admit_end - admit_start,
        "admitted_to_first_encode_s": intervals[0][0] - admit_end,
        "injection_hold_in_queue_measurement": True,
        "encode_window_s": max(end for _, end in intervals) - intervals[0][0],
        "encode_sum_s": sum(end - start for start, end in intervals),
        "released_to_batch_complete_s": finished[run_id] - release_time,
        "small_job_after_admit_s": finished[small_id] - small_end,
        "bulk_encodes_started_before_small_done": encodes_before_small_done,
        "status_s": status_s,
        "download_and_verify_s": download_s,
        "download_bytes": download_bytes,
        "finish_sql_total": sum(finish_sql),
        "finish_sql_max": max(finish_sql),
        "fixture_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "peak_sequential_upload_spool_bytes": max(staged_uploads),
        "retained_store_bytes": sum(
            p.stat().st_size for p in (tmp_path / "artifacts").rglob("*") if p.is_file()
        ),
        "min_source_headroom_at_admit_s": source_headroom_at_admit,
        "min_source_headroom_at_completion_s": source_headroom_at_completion,
        "min_output_headroom_s": _remaining_s(expires_at),
        "ordered_output_sha256": hashlib.sha256("".join(hashes).encode()).hexdigest(),
    }
    assert result["min_output_headroom_s"] > 60
    print("media-scale " + json.dumps(result, sort_keys=True), flush=True)
