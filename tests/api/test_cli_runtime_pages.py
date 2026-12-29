"""Replay real CLI GETs against the token-protected app, without external traffic."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.core.db import dispose_engine, get_session
from app.core.models import ProviderCallRecord, RunRecord, Site, UsageMeterEvent
from app.domain.commercial.service import CommercialService, ServiceAuditContext
from cli.npcink_cli.app import run
from cli.npcink_cli.http import ApiResponse
from tests.api.test_admin_cli_tokens import _build_admin_client, _cli_headers, _issue_token
from tests.api.test_media_observability_admin import _run_record
from tests.conftest import build_internal_headers

PATH = "/internal/admin/v1/runtime-telemetry/runs"


class LocalTransport:
    def __init__(self, client):
        self.client = client
        self.calls = 0

    def get(self, url, headers, timeout):
        self.calls += 1
        parsed = urlsplit(url)
        response = self.client.get(parsed.path + "?" + parsed.query, headers=headers)
        return ApiResponse(response.status_code, response.headers, response.content)


def test_scoped_run_pages_and_lifecycle(tmp_path: Path, capsys):
    db, client = _build_admin_client(tmp_path)
    try:
        token = _issue_token(client)["token"]
        client.cookies.clear()
        now = datetime.now(UTC) - timedelta(minutes=10)
        with get_session(db) as session:
            for site in ("alpha", "beta"):
                session.add(Site(site_id=site, name="private", site_url="https://private.example"))
            session.flush()
            for i in range(104):
                r = _run_record(
                    f"run_{i:03}",
                    "beta" if i == 103 else "alpha",
                    status="failed",
                    now=now - timedelta(seconds=int(i == 0)),
                )
                r.callback_last_error_message = "private"
                r.callback_last_error_code = "private"
                if i == 102:
                    r.callback_status = "pending"
                    r.callback_attempt_count = 2
                    r.callback_last_attempt_at = now
                    r.callback_next_attempt_at = now + timedelta(minutes=1)
                    r.callback_last_error_code = "runtime.callback_timeout"
                    r.worker_eligible_at = r.started_at
                    r.retention_expires_at = now + timedelta(days=1)
                if i == 101:
                    r.cancel_requested_at = now
                    r.canceled_at = now
                    r.status = "canceled"
                    r.result_purged_at = now
                session.add(r)
            session.commit()
        transport = LocalTransport(client)
        env = {"NPCINK_CLOUD_TOKEN": token}
        start = (now - timedelta(minutes=2)).isoformat()
        end = (now + timedelta(minutes=2)).isoformat()
        args = ["--from", start, "--to", end, "--site-id", "alpha", "--capability", "vision"]

        def read(*argv):
            result = run(
                ["--format", "contract", "diagnostics", *argv], environ=env, transport=transport
            )
            output = capsys.readouterr()
            assert result == 0, output.err
            assert "private" not in output.out
            return json.loads(output.out)["data"]

        first = read("runs", *args, "--limit", "100")
        assert first["truncated"] and not first["snapshot"]
        cursor = first["next_before"]
        second = read("runs", *args, "--limit", "100", "--before", cursor)
        assert not second["truncated"] and second["next_before"] is None
        assert [r["run_id"] for r in first["items"] + second["items"]] == [
            f"run_{i:03}" for i in range(102, -1, -1)
        ]
        detail = read("runs", *args, "--run-id", "run_102")["items"][0]
        assert detail["callback_status"] == "pending" and detail["callback_attempt_count"] == 2
        assert detail["callback_last_error_code"] == "runtime.callback_timeout"
        assert detail["callback_last_attempt_at"] == now.isoformat()
        assert detail["callback_next_attempt_at"] == (now + timedelta(minutes=1)).isoformat()
        assert (
            detail["worker_eligible_at"] == detail["started_at"] < detail["processing_started_at"]
        )
        assert detail["selected_instance_id"] == "cloud-worker"
        assert detail["retention_expires_at"] == (now + timedelta(days=1)).isoformat()
        canceled = first["items"][1]
        assert (
            canceled["cancel_requested_at"]
            == canceled["canceled_at"]
            == canceled["result_purged_at"]
            == now.isoformat()
        )
        assert canceled["callback_last_error_code"] is None
        assert read("runs", *args, "--run-id", "run_103")["items"] == []
        assert read("runtime", *args)["totals"]["runs"] == 103
        assert (
            read("runtime", "--since", (now - timedelta(days=1)).isoformat())["filters"][
                "recent_minutes"
            ]
            == 60
        )
        assert transport.calls == 6
        for extra in (
            ["--before", cursor],
            [*args, "--before", "invalid"],
            [*args, "--before", cursor, "--run-id", "run_102"],
        ):
            assert run(["diagnostics", "runs", *extra], environ=env, transport=transport) == 2
        assert transport.calls == 6
        for params in (
            {"before": cursor},
            {"since": start, "until": end, "before": "bad"},
            {"since": start, "until": end, "before": f"{now.date()}|x"},
            {
                "since": start,
                "until": end,
                "before": cursor,
                "run_id": "run_102",
                "site_id": "alpha",
            },
        ):
            assert client.get(PATH, headers=_cli_headers(token), params=params).status_code == 422
        web = client.get(PATH, headers=build_internal_headers()).json()["data"]
        assert "before" not in web and "callback_status" not in web["items"][0]
        with get_session(db) as session:
            assert session.scalar(select(func.count()).select_from(RunRecord)) == 104
            for model in (ProviderCallRecord, UsageMeterEvent):
                assert session.scalar(select(func.count()).select_from(model)) == 0
    finally:
        dispose_engine(db)


def test_overview_reuses_worker_and_budget_facts_only(tmp_path, capsys):
    db, client = _build_admin_client(tmp_path)
    try:
        token = _issue_token(client)["token"]
        client.cookies.clear()
        CommercialService(db).record_service_audit_event(
            audit_context=ServiceAuditContext(
                trace_id="",
                idempotency_key="",
                method="POST",
                path="/internal/workers/runtime_queue/heartbeat",
                actor_kind="system_worker",
                actor_ref="runtime_queue",
            ),
            event_kind="worker.heartbeat",
            outcome="succeeded",
            scope_kind="worker",
            scope_id="runtime_queue",
            payload_json={
                "worker_id": "runtime_queue",
                "recorded_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
                "status": "private",
            },
        )
        transport = LocalTransport(client)
        assert (
            run(
                [
                    "overview",
                    "--runtime-recent-minutes",
                    "17",
                    "--hosted-model-recent-minutes",
                    "23",
                ],
                environ={"NPCINK_CLOUD_TOKEN": token},
                transport=transport,
            )
            == 0
        )
        overview = json.loads(capsys.readouterr().out)
        assert transport.calls == 1
        assert overview["runtime_diagnostics"]["filters"]["recent_minutes"] == 17
        assert overview["runtime_telemetry"]["filters"]["recent_minutes"] == 23
        assert overview["provider_budget"]["period_timezone"] == "UTC"
        assert "connections" in overview["provider_budget"]
        workers = {row["worker_id"]: row for row in overview["worker_heartbeats"]}
        assert workers["runtime_queue"]["freshness"] == "stale"
        assert workers["runtime_queue"]["age_seconds"] >= 86400
        assert workers["callback_dispatch"]["freshness"] == "missing"
        assert workers["callback_dispatch"]["last_seen_at"] is None
        assert "private" not in json.dumps(workers)
        assert "worker.runtime_queue.fresh" in overview["operational_readiness"]["failed_checks"]
        for path in (
            "provider-connections",
            "runtime-profiles",
            "sites",
            "ai-resources",
            "site-knowledge-vector-profile",
            "subscriptions",
        ):
            assert (
                client.get("/internal/admin/v1/" + path, headers=_cli_headers(token)).status_code
                == 403
            )
    finally:
        dispose_engine(db)


def test_exact_event_read_excludes_neighboring_calls_and_meters(tmp_path: Path, capsys):
    db, client = _build_admin_client(tmp_path)
    try:
        token = _issue_token(client)["token"]
        client.cookies.clear()
        now = datetime.now(UTC) - timedelta(minutes=2)
        with get_session(db) as session:
            session.add(Site(site_id="a", name="private"))
            session.flush()
            for i in range(7):
                key = f"run_{i}"
                session.add(
                    _run_record(key, "a", status="failed" if not i else "succeeded", now=now)
                )
                session.flush()
                session.add(
                    ProviderCallRecord(
                        run_id=key,
                        provider_id="p",
                        model_id="m",
                        instance_id="i",
                        region="r",
                        latency_ms=198,
                        error_code=None if i else "probe.failed",
                        created_at=now,
                    )
                )
            for i in range(14):
                session.add(
                    UsageMeterEvent(
                        site_id="a",
                        run_id=f"run_{1 + i % 6}",
                        meter_key="tokens_in",
                        event_kind="provider_call",
                        dedupe_key=str(i),
                        quantity=1,
                        created_at=now,
                    )
                )
            session.commit()
        transport = LocalTransport(client)

        def read(dataset, *filters):
            args = [
                "diagnostics",
                "events",
                "--dataset",
                dataset,
                "--site-id",
                "a",
                "--from",
                (now - timedelta(minutes=1)).isoformat(),
                "--to",
                (now + timedelta(minutes=1)).isoformat(),
                *filters,
            ]
            assert run(args, environ={"NPCINK_CLOUD_TOKEN": token}, transport=transport) == 0
            return json.loads(capsys.readouterr().out)["items"]

        assert len(read("provider-calls")) == 7 and len(read("meters")) == 14
        (call,) = read("provider-calls", "--run-id", "run_0")
        assert call["run_id"] == "run_0" and call["error_code"] == "probe.failed"
        assert read("meters", "--run-id", "run_0") == []
        assert transport.calls == 4
        with get_session(db) as session:
            assert session.scalar(select(func.count()).select_from(ProviderCallRecord)) == 7
            assert session.scalar(select(func.count()).select_from(UsageMeterEvent)) == 14
    finally:
        dispose_engine(db)
