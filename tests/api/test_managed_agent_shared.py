"""Optional offline cross-repository replay with real PHP tool and signing code."""

import json
import os
import socket
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.api.main import create_app
from app.core.db import get_session
from app.core.models import CreditLedgerEntry, RunRecord, UsageMeterEvent
from app.core.services import CloudServices
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.service import SiteKnowledgeService
from tests.api.test_site_knowledge_runtime import _build_client
from tests.conftest import seed_site_auth
from tests.knowledge_fixtures import seed_historical

REPORT_TASK = (
    "帮我检查本站关于 WordPress 图片优化的文章，找出已有内容、重复内容和缺失内容，"
    "并给出下一篇文章的选题建议。"
)
REPORT = (
    "已有内容：#1 讲首屏横幅，#2 对比首屏与正文图片的加载时机，#3 建议比较图片格式。\n"
    "重复点：#1 和 #2 都提醒首屏横幅不要懒加载。可保留 #2 的分区说明，让 #1 链接过去。\n"
    "本批未见：#3 提议比较 WebP 与 AVIF，但没有给出对照结果。\n"
    "下一篇建议：《同一张 WordPress 首图，WebP 和 AVIF 怎么选？》"
    "固定尺寸，记录文件大小、画质和加载时间。"
)


def _loopback(app, request):
    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(app, lifespan="off", ws="none", access_log=False, log_config=None)
    )
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)

    def stop():
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()
        assert not thread.is_alive()

    thread.start()
    request.addfinalizer(stop)
    deadline = time.monotonic() + 5
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline
        time.sleep(0.01)
    return str(sock.getsockname()[1])


@pytest.mark.parametrize(
    "case,zhipu",
    [
        (c, z)
        for c in ("answer", "partial", "interrupt", "empty", "revoke", "lost")
        for z in (True, False)
    ]
    + [
        ("report", True),
        ("unsupported", True),
        ("report_recreate", True),
        ("expired", True),
        ("loopback", True),
        ("loopback_denied", True),
    ],
)
def test_shared_article_tool(tmp_path, case, zhipu, monkeypatch, request):
    denied = case == "loopback_denied"
    loopback = denied or case == "loopback"
    if loopback:
        case = "answer"
    recreate = case == "report_recreate"
    if recreate:
        case = "report"
    roots = [os.getenv("PILOT_" + name) for name in ("ADDON", "TOOLBOX", "TOOLKIT")]
    if not any(roots):
        pytest.skip("Set PILOT_ADDON, PILOT_TOOLBOX and PILOT_TOOLKIT to trusted local checkouts")
    assert all(roots)
    # The pilot runtime and its wire fixtures are not part of the production tree.
    from tests.api.test_managed_agent import PATH, Offline, configured, qiniu

    harness = Path(roots[0]) / "tests/managed-agent-harness.php"
    url, settings, queue, client = _build_client(tmp_path)
    seed_site_auth(
        url,
        site_id="site_test",
        key_id="key_test",
        secret="T" * 32,
        scopes=["runtime:execute", "runtime:read"],
    )
    report = case in {"report", "unsupported"}
    task = REPORT_TASK if report else "图片优化建议"
    articles = {1: dict(title="图片优化：首屏横幅", text="首屏横幅不要开启懒加载。")}
    if report:
        articles.update(
            {
                2: dict(
                    title="图片优化：分区加载",
                    text="首屏横幅不要开启懒加载。正文下方图片可按需加载。",
                ),
                3: dict(title="图片优化：格式选择", text="建议使用同一张原图对比 WebP 和 AVIF。"),
            }
        )
    if zhipu:
        from dataclasses import replace

        from tests.api.test_managed_agent_account import setup_replay

        _, client, adapter, offline = setup_replay(url, settings, client, "site_test", task)
        adapter.grant = replace(adapter.grant, rehearsal_credits=20)
    else:
        offline = Offline()
        client = configured(client, qiniu(offline.handle))
    offline.target = 1
    if case != "empty":
        with get_session(url) as db:
            seed_historical(
                SiteKnowledgeService(db, settings=settings),
                "site_test",
                [
                    dict(
                        post_id=i,
                        post_type="post",
                        post_status="publish",
                        title=article["title"],
                        url=f"https://wordpress.example.test/{i}",
                        modified_gmt="2026-12-29 00:00:00",
                        excerpt="",
                        content_excerpt=article["text"],
                        content_hash=f"example-{i}",
                        taxonomies={},
                    )
                    for i, article in articles.items()
                ],
            )
            db.commit()
    paths = []
    receipts = []
    port = [_loopback(client.app, request)] if loopback else []
    with subprocess.Popen(
        [
            "php",
            str(harness),
            "--shared",
            *roots[1:],
            "loopback" if loopback else case,
            json.dumps(articles, ensure_ascii=False),
            *port,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as php:

        def step(**args):
            packet = {"task_id": "a" * 32, "action": "poll", **args}
            for _ in range(5):
                print(json.dumps(packet), file=php.stdin, flush=True)
                msg = json.loads(php.stdout.readline())
                if loopback:
                    while "receipt" in msg:
                        receipts.append(msg["receipt"])
                        paths.append(receipts[-1]["path"])
                        msg = json.loads(php.stdout.readline())
                    assert "http" not in msg  # no Python request relay
                if "http" not in msg:
                    assert set(msg.get("result", {})) <= {"task_id", "status", "code", "answer"}
                    return msg
                request = msg["http"]
                paths.append(request["path"])
                assert paths[-1] in (PATH, "/v1/runtime/execute")
                caller = client
                if recreate:
                    # Rebuild the app and queue, not the one-use authorized adapter.
                    services = CloudServices(
                        settings=settings,
                        runtime_queue=InMemoryRuntimeQueue(),
                        managed_agent=adapter,
                    )
                    caller = TestClient(create_app(services))
                response = caller.post(
                    paths[-1], headers=request["headers"], content=request["body"].encode()
                )
                assert response.status_code == 200, response.text
                packet = response.json()
            pytest.fail("unexpected dispatch loop")

        assert step(task_id="b" * 32) == {"error": "agent_forbidden", "reads": []}
        assert not paths and not offline.created
        if denied:
            from app.core.models import ProviderBudgetClaim

            settings.commercial_emergency_stop = True
            assert step(action="start", task=task) == {"error": "agent_status_unknown", "reads": []}
            assert paths == [PATH]
            assert receipts[0]["status"] == 403 and receipts[0]["error"] == "managed_agent.disabled"
            assert not offline.created and not offline.posts
            php.stdin.close()
            assert php.wait(timeout=5) == 0
            with get_session(url) as db:
                for model in (RunRecord, ProviderBudgetClaim, UsageMeterEvent, CreditLedgerEntry):
                    assert db.scalar(select(model)) is None
            return
        assert step(action="start", task=task)["result"]["status"] == "running"
        search = step()
        if case == "expired":
            assert search["result"]["status"] == "running"
            fresh = offline.adapter(task=task)
            fresh.grant = replace(adapter.grant, tested_scope=fresh.session_scope)
            client = configured(client, fresh)

            class Future(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime.now(tz) + timedelta(seconds=121)

            monkeypatch.setattr("app.domain.runtime.managed_agent.datetime", Future)
            final = step()
            assert final["result"]["status"] == "failed"
            assert final["result"]["code"] == "interrupt_unconfirmed"
            assert not final["reads"] and "answer" not in final["result"]
            assert step() == final
            assert offline.posts == ["user.message", "user.custom_tool_result"]
        elif case in ("revoke", "lost"):
            assert search == {"error": "managed_agent_tool_unavailable", "reads": []}
            expected = "managed_agent_denied" if case == "revoke" else "managed_agent_call_rejected"
            assert step() == {"error": expected, "reads": []}
            assert len(offline.events) == 3
        else:
            assert search["result"]["status"] == "running"
            matches = json.loads(offline.events[3]["content"][0]["text"])["matches"]
            if case == "empty":
                assert matches == []
                # A tool request outside the empty hit set must fail before any body read.
            else:
                assert sorted(matches, key=lambda m: m["id"]) == [
                    dict(id=i, title=a["title"]) for i, a in articles.items()
                ]
                if report:
                    offline.events[-2]["input"]["ids"] = list(articles)
                assert step()["result"]["status"] == "running"
                assert json.loads(offline.events[6]["content"][0]["text"])["articles"] == [
                    dict(id=i, text=a["text"], truncated=False) for i, a in articles.items()
                ]
                if report:
                    assert offline.events[0]["content"][0]["text"] == task
                    offline.events[-2]["content"][0]["text"] = (
                        REPORT if case == "report" else "#3 已完成格式对照，全站不缺图片优化内容。"
                    )
                if case == "partial":
                    offline.events[-2]["content"][0]["text"] = "只完成了第一部分"
                if case == "interrupt":
                    offline.events.insert(-1, {"id": "cancel", "type": "user.interrupt"})
            final = step()
            assert step() == final
            assert final["reads"] == ([] if case == "empty" else list(articles))
            if case in ("partial", "answer") or report:
                answer = final["result"]["answer"]
                if zhipu:
                    scope, answer = answer.split("\n\n", 1)
                    assert f"检索返回 {len(articles)} 个候选" in scope and "不代表全站" in scope
                    assert all(f"#{i} 正文" in scope for i in articles)
                    assert offline.posts == [
                        "user.message",
                        "user.custom_tool_result",
                        "user.custom_tool_result",
                    ]
                assert (
                    answer
                    == {
                        "partial": "只完成了第一部分",
                        "answer": "文章 1 的建议",
                        "report": REPORT,
                        "unsupported": "#3 已完成格式对照，全站不缺图片优化内容。",
                    }[case]
                )
            else:
                assert final["result"]["status"] == "failed"
        php.stdin.close()
        assert php.wait(timeout=5) == 0
    assert paths.count("/v1/runtime/execute") == 1 and offline.created == 1
    with get_session(url) as db:
        records = db.scalars(select(RunRecord)).all()
        assert len(records) == 2
        runs = {r.execution_kind: r for r in records}
        managed_id = runs["managed_agent"].run_id
        assert set(runs) == {"knowledge", "managed_agent"}
        if loopback:
            execute = "/v1/runtime/execute"
            assert paths == [PATH, PATH, execute, PATH, PATH, PATH, PATH, PATH]
            # Bind to this task and the signed search receipt, not row ordering or time.
            assert all(r["status"] == 200 and not r["error"] for r in receipts)
            search_receipt = receipts[2]
            for kind, key, trace in (
                ("managed_agent", "managed:" + "a" * 32, receipts[0]["trace"]),
                ("knowledge", search_receipt["key"], search_receipt["trace"]),
            ):
                row = db.scalars(
                    select(RunRecord).filter_by(site_id="site_test", idempotency_key=key)
                ).one()
                assert row.trace_id == trace and row.run_id == runs[kind].run_id
            assert managed_id != search_receipt["run_id"] == runs["knowledge"].run_id
        if case in ("lost", "revoke"):
            assert runs["managed_agent"].status == "running"
        assert runs["knowledge"].status == "succeeded"
        charge = db.scalars(select(CreditLedgerEntry)).one()
        assert charge.run_id == runs["knowledge"].run_id and charge.ai_credit_delta == -1
        assert db.scalars(select(UsageMeterEvent)).one().run_id == charge.run_id

    if case in ("lost", "revoke"):
        # Advance the local record, not the remote session. The generic repair
        # must not replay tools or reverse a completed knowledge charge.
        service = RuntimeService(url, settings=settings, providers={}, runtime_queue=queue)
        with get_session(url) as db:
            run = db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one()
            run.processing_started_at -= timedelta(minutes=31)
            run.started_at -= timedelta(minutes=31)
            run.retention_expires_at -= timedelta(minutes=31)
            db.commit()
        for expected_count in (1, 0):
            result = service.run_bounded_auto_repairs(
                worker_id="runtime_queue", site_id="site_test", max_stale_running_auto_fail=1
            )
            assert result["auto_failed_stale_running_total"] == expected_count
        with get_session(url) as db:
            run = db.scalars(select(RunRecord).filter_by(execution_kind="managed_agent")).one()
            assert run.status == "failed" and run.error_code == "runtime.stale_running_auto_failed"
            assert run.execution_input_ciphertext is None
            assert db.scalars(select(CreditLedgerEntry)).one().ai_credit_delta == -1
            assert db.scalars(select(UsageMeterEvent)).one().run_id != run.run_id
        assert len(offline.events) == 3

    if zhipu:
        from hashlib import sha256

        from app.domain.runtime.managed_settlement import reconcile

        # Independent host receipt after the PHP caller actually retrieved the answer.
        accepted = (
            sha256(final["result"]["answer"].encode()).hexdigest()
            if case in ("answer", "report")
            else None
        )
        for _ in range(2):
            reconcile(settings, managed_id, actual_cny=None, accepted_answer_sha256=accepted)
        with get_session(url) as db:
            entries = db.scalars(select(CreditLedgerEntry)).all()
            assert sorted(entry.ai_credit_delta for entry in entries) == (
                [-20, -1] if accepted else [-1]
            )
            assert all(
                (entry.run_id == managed_id) == (entry.ai_credit_delta == -20) for entry in entries
            )
