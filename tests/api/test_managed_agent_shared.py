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


def _loopback(app, request, sock):
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(app, lifespan="on", ws="none", access_log=False, log_config=None)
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
        ("markdown", True),
        ("markdown-catalog", True),
        ("markdown-daily", True),
        ("markdown-partial", True),
        ("markdown-blank", True),
        ("markdown-change", True),
        ("markdown-revoke", True),
        ("signed_delivery", True),
        ("dispatch", True),
        ("dispatch_http", True),
        ("dispatch_unready", True),
        ("dispatch_lost_ack", True),
        ("report", True),
        ("unsupported", True),
        ("report_recreate", True),
        ("expired", True),
        ("loopback", True),
        ("loopback_denied", True),
    ],
)
def test_shared_article_tool(tmp_path, case, zhipu, monkeypatch, request, historical_vector_hits):
    daily_reader = case in ("markdown-daily", "markdown-partial", "markdown-blank")
    unready = case == "dispatch_unready"
    lost_ack = case == "dispatch_lost_ack"
    direct = case == "dispatch_http"
    check_edge = case == "dispatch"
    dispatch = direct or unready or lost_ack or check_edge
    if dispatch:
        case = "answer"
    signed = case == "signed_delivery"
    if signed:
        case = "answer"
    denied = case == "loopback_denied"
    loopback = direct or denied or case == "loopback"
    if loopback:
        sock = socket.socket()
        request.addfinalizer(sock.close)
        sock.bind(("127.0.0.1", 0))
        case = "answer"
    recreate = case == "report_recreate"
    if recreate:
        case = "report"
    roots = [os.getenv("PILOT_" + name) for name in ("ADDON", "TOOLBOX", "TOOLKIT")]
    if not any(roots):
        pytest.skip("Set PILOT_ADDON, PILOT_TOOLBOX and PILOT_TOOLKIT to trusted local checkouts")
    assert all(roots)
    # The pilot runtime and its wire fixtures are not part of the production tree.
    from tests.api.test_managed_agent import PATH, configured

    harness = Path(roots[0]) / "tests/managed-agent-harness.php"
    url, settings, queue, client = _build_client(
        tmp_path,
        settings_overrides={"environment": "development"} if dispatch or daily_reader else None,
    )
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
    catalog = case == "markdown-catalog"
    if catalog:
        task = "查看分类和最新文章，再检索图片优化并阅读命中文章。"
    reader = case.startswith("markdown")
    if reader:
        if not os.getenv("WP_REPLAY_ROOT"):
            pytest.skip("Requires trusted WordPress and AI sources")
        import httpx

        from app.adapters.providers.zhipu_managed import (
            _POSTS,
            _READER,
            _READER_SYSTEM,
            _TERMS,
            _TOOLS,
            ZhipuReplay,
        )
        from tests.api.test_zhipu_managed import ZhipuWire

        offline = ZhipuWire()
        if not daily_reader:
            adapter = ZhipuReplay(
                api_key="offline",
                agent_id="agt_pilot",
                environment_id="env_pilot",
                approved_task=task,
                transport=httpx.MockTransport(offline.handle),
                reader=True,
                terms=catalog,
            )
            client = configured(client, adapter)
        articles[1]["html"] = (
            "<h2>示例</h2><div hidden>PRIVATE<b>PRIVATE</b>PRIVATE</div><script>PRIVATE</script>"
            '<p><a href="https://PRIVATE/">详情</a><img src="PRIVATE"></p>'
            "<pre><code>start();</code></pre><p>https://PRIVATE/path?key=PRIVATE</p>"
            '<p><a href="https://PRIVATE/">https:<span>//PRIVATE/path</span></a></p>'
            "<table><tr><th>方案</th><th>数量</th></tr><tr><td>A</td><td>42</td></tr></table>"
            "<p>" + "中文🙂 " * 620 + "</p><p>末段证据</p>"
        )
    if case == "markdown-blank":
        articles[1]["html"] = "<p>&nbsp;</p>"
    if zhipu and (not reader or daily_reader):
        if dispatch or daily_reader:
            from contextlib import ExitStack

            import httpx

            from app.core.config import ManagedBinding
            from tests.api.test_zhipu_dispatch import configure_dispatch_account
            from tests.api.test_zhipu_managed import ZhipuWire

            offline = ZhipuWire()
            account_revision = configure_dispatch_account(client, url)
            assert client.post(PATH).status_code == 404

            def transport(req):
                assert req.headers["authorization"] == "Bearer synthetic-only-key"
                req.headers["authorization"] = "Bearer offline"
                return offline.handle(req)

            monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(transport))
            host = ExitStack()
            request.addfinalizer(host.close)
            settings.managed_binding = ManagedBinding(
                site_id="site_test",
                key_id="key_test",
                agent_id="agt_pilot",
                environment_id="env_pilot",
                account_revision=account_revision,
            )
            client = TestClient(create_app(client.app.state.services))
            if not direct:
                host.enter_context(client)
        else:
            from dataclasses import replace

            from tests.api.test_managed_agent_account import setup_replay

            _, replay_client, adapter, offline = setup_replay(
                url, settings, client, "site_test", task
            )
            adapter.grant = replace(
                adapter.grant, rehearsal_credits=5 if signed else 20, signed_delivery=signed
            )
            client = replay_client
    elif not zhipu:
        from tests.api import test_managed_agent as legacy

        qiniu = getattr(legacy, "qiniu", None)
        if not callable(qiniu):
            pytest.fail("Qiniu cases require the original multi-provider fixture")
        offline = legacy.Offline()
        client = configured(client, qiniu(offline.handle))
    if reader:
        offline.reader = True
        offline.snapshot["agent"].update(tools=[_TOOLS[0], _READER], system=_READER_SYSTEM)
        if catalog:
            offline.snapshot["agent"]["tools"].extend([_TERMS, _POSTS])
            articles[1]["html"] = "<h2>图片优化</h2><p>首屏横幅不要开启懒加载。</p>"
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
    if unready:
        # No live SDK or collection: exercise the real missing-index path.
        monkeypatch.setattr(
            "app.domain.site_knowledge.service.build_vector_backend", lambda _: None
        )
    elif dispatch or daily_reader:
        from types import SimpleNamespace

        from app.domain.site_knowledge.backends import VectorSearchHit

        def search_index(**kwargs):
            assert kwargs["site_id"] == "site_test" and kwargs["statuses"] == ["publish"]
            return [
                VectorSearchHit(
                    1,
                    "post",
                    1,
                    0,
                    0,
                    "post",
                    "publish",
                    articles[1]["title"],
                    "https://wordpress.example.test/1",
                    articles[1]["text"],
                    0.9,
                )
            ]

        monkeypatch.setattr(
            "app.domain.site_knowledge.service.build_vector_backend",
            lambda _: SimpleNamespace(search=search_index),
        )
    edge_packets = []
    paths = []
    receipts = []
    port = [_loopback(client.app, request, sock)] if loopback else []
    with subprocess.Popen(
        [
            "php",
            str(harness),
            "--shared",
            *roots[1:],
            "direct" if direct else "loopback" if loopback else case,
            json.dumps(articles, ensure_ascii=False),
            *port,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as php:

        def step(question=None, **args):
            packet = question or {"task_id": "a" * 32, "action": "poll", **args}
            for _ in range(10 if question else 5):
                print(json.dumps(packet), file=php.stdin, flush=True)
                msg = json.loads(php.stdout.readline())
                if loopback:
                    while "receipt" in msg:
                        receipts.append(msg["receipt"])
                        paths.append(receipts[-1]["path"])
                        msg = json.loads(php.stdout.readline())
                    assert "http" not in msg  # no Python request relay
                if "http" not in msg:
                    if question and "error" not in msg:
                        assert set(msg.get("result", {})) == {
                            "action",
                            "message",
                            "run_id",
                            "article_links",
                        }, msg
                        # This fixture has no local permalink resolver.
                        assert msg["result"]["article_links"] is None
                    else:
                        assert set(msg.get("result", {})) <= {"task_id", "status", "code", "answer"}
                    return msg
                request = msg["http"]
                paths.append(request["path"])
                assert paths[-1] in (PATH, "/v1/runtime/execute")
                if check_edge:
                    if not edge_packets:
                        # Identical JSON semantics but different bytes: Cloud must reject
                        # before task creation and still accept the original signed packet.
                        rejected = client.post(
                            PATH,
                            headers=request["headers"],
                            content=request["body"].encode() + b" ",
                        )
                        assert rejected.status_code in {401, 403}
                        assert not offline.created
                        with get_session(url) as db:
                            assert db.scalar(select(RunRecord)) is None
                    edge_packets.append(request)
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
                if case == "markdown-blank" and len(paths) == 6:
                    page = json.loads(request["body"])["results"][0]["data"]["articles"][0]
                    assert page["text"] == "\xa0" and page["next_offset"] == 0
                    assert response.status_code == 409, response.text
                else:
                    assert response.status_code == 200, response.text
                packet = response.json()
                if lost_ack and json.loads(request["body"]).get("action") == "delivered":
                    # Server committed, but the signed caller did not receive confirmation.
                    packet = {}
            pytest.fail("unexpected dispatch loop")

        assert step(task_id="b" * 32) == {"error": "agent_forbidden", "reads": []}
        assert not paths and not offline.created
        if direct:
            assert step(action="start", task="other")["error"] == "managed_agent_denied"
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
        if not dispatch or unready:
            assert step(action="start", task=task)["result"]["status"] == "running"
            if catalog:

                def invoke(cid, name, **kwargs):
                    offline.events[-2].update(id=cid, name=name, input=kwargs)
                    offline.events[-1]["stop_reason"]["event_ids"] = [cid]
                    response = step()
                    assert response.get("result", {}).get("status") == "running", response
                    return json.loads(offline.events[-3]["content"][0]["text"])

                assert invoke("cats", "list_taxonomy_terms", taxonomy="category")["terms"] == [
                    dict(name="Garden", count=3)
                ]
                assert (
                    invoke("latest", "list_posts", order="DESC", limit=1, membership=True)[
                        "window"
                    ][0]["tags"]
                    == []
                )
                assert (
                    invoke("evt_search", "search_articles", query="图片优化")["matches"][0]["id"]
                    == 1
                )
                page = invoke("evt_read", "get_article", ids=[1], offset=0)["articles"][0]
                assert "## 图片优化" in page["text"] and not page["next_offset"]
                final = step()
                assert final["reads"] == ["category", "list", "batch", 1] and step() == final
                assert "已读至末段" in final["result"]["answer"]
                assert paths.count("/v1/runtime/execute") == 1 and offline.created == 1
                assert offline.posts == ["user.message"] + ["user.custom_tool_result"] * 4
                with get_session(url) as db:
                    from app.core.models import ProviderBudgetClaim

                    assert db.scalar(select(CreditLedgerEntry)) is None
                    assert db.scalar(select(ProviderBudgetClaim)) is None
                php.stdin.close()
                assert php.wait(timeout=5) == 0
                return
            search = step()
        if reader:
            assert search["reads"] == [] and search["result"]["status"] == "running"
            offline.events[-2].update(
                id="evt_read" if case == "markdown-partial" else "evt_first",
                input={"ids": [1], "offset": 0},
            )
            offline.events[-1]["stop_reason"]["event_ids"] = [offline.events[-2]["id"]]
            first = step()
            if case == "markdown-blank":
                assert "error" in first and first["reads"] == [1]
                assert offline.posts == ["user.message", "user.custom_tool_result"]
                with get_session(url) as db:
                    assert not db.scalars(select(CreditLedgerEntry)).all()
                php.stdin.close()
                assert php.wait(timeout=5) == 0
                return
            assert first["reads"] == [1] and first.get("result", {}).get("status") == "running", (
                first
            )
            payload = json.loads(offline.events[-3]["content"][0]["text"])
            assert "未提供不等于" in payload["evidence_scope"]
            page = payload["articles"][0]
            assert page["links"] == 2 and page["images"] == 1 and page["truncated"]
            assert page["next_offset"] == len(page["text"].encode()) > 2000
            assert all(
                token in page["text"]
                for token in ("## 示例", "〔链接1〕详情", "〔图片1〕", "```", "start();")
            ), page["text"][:130]
            assert (
                page["text"].count("网址已省略") == 2
                and "PRIVATE" not in str(payload)
                and "version" not in page
                and "末段证据" not in page["text"]
            )
            assert "方案 | 数量" in page["text"] and "A | 42" in page["text"], page["text"][:140]
            if case == "markdown-partial":
                assert "正文节选" in step()["result"]["answer"]
                with get_session(url) as db:
                    assert not db.scalars(select(CreditLedgerEntry)).all()
                php.stdin.close()
                assert php.wait(timeout=5) == 0
                return
            offline.events[-2]["input"]["offset"] = page["next_offset"]
            last = step()
            if case in ("markdown", "markdown-daily"):
                assert last["reads"] == [1, 1] and last["result"]["status"] == "running", last
                tail = json.loads(offline.events[-3]["content"][0]["text"])["articles"][0]
                assert tail["truncated"] and tail["next_offset"] == 0 and "末段证据" in tail["text"]
                assert (page["text"] + tail["text"]).replace("\n", "").count("中文🙂") == 620
                final = step()
                assert "已读至末段" in final["result"]["answer"]
                assert step() == final
                if daily_reader:
                    with get_session(url) as db:
                        fee = db.scalars(select(CreditLedgerEntry)).one()
                        assert (
                            fee.source_type == "managed_agent_delivery"
                            and fee.ai_credit_delta == -5
                        )
                        assert len(db.scalars(select(RunRecord)).all()) == 2
                    assert offline.created == 1 and len(offline.posts) == 4
            else:
                assert "error" in last and last["reads"] == (
                    [1, 1] if case == "markdown-change" else [1]
                ), last
                assert len(offline.posts) == 3
            php.stdin.close()
            assert php.wait(timeout=5) == 0
            return
        if unready:
            assert search == {"error": "managed_agent_tool_unavailable", "reads": []}, search
            assert offline.posts == ["user.message"]
            with get_session(url) as db:
                failed = db.scalars(select(RunRecord).filter_by(execution_kind="knowledge")).one()
                assert failed.error_code == "site_knowledge.index_not_ready"
                entries = db.scalars(select(CreditLedgerEntry)).all()
                assert not entries  # No priced provider call.
            php.stdin.close()
            assert php.wait(timeout=5) == 0
            return
        elif dispatch:
            # The actual Smart Ask handler, not a script driving individual tool steps.
            reply = step(question=task)
            if check_edge:
                assert len(edge_packets) == 8
                subprocess.run(
                    ["node", str(Path(__file__).parents[1] / "contract/wp119-agent-packets.mjs")],
                    input=json.dumps(edge_packets),
                    text=True,
                    check=True,
                    timeout=10,
                )
            if lost_ack:
                assert reply == {"error": "agent_pending", "reads": [1]}
                before = len(paths)
                reply = step(question=task)
                assert paths[before:] == [PATH]
            assert reply["reads"] == [1] and reply["result"]["action"] == "managed"
            answer = reply["result"]["message"]
            assert answer.count("本次范围") == 1 and "#1 正文" in answer
            assert answer.endswith("文章 1 的建议")
            assert offline.posts == [
                "user.message",
                "user.custom_tool_result",
                "user.custom_tool_result",
            ]
        elif case == "expired":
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
                ("managed_agent", "managed:" + receipts[0]["task"], receipts[0]["trace"]),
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
        charges = db.scalars(select(CreditLedgerEntry)).all()
        if signed or dispatch:
            assert len(charges) == 1
            (fee,) = [e for e in charges if e.run_id == managed_id]
            assert fee.source_type == "managed_agent_delivery" and fee.ai_credit_delta == -5
            assert paths == [PATH, PATH, "/v1/runtime/execute"] + [PATH] * (
                5 if dispatch and not lost_ack else 6
            )
        else:
            assert not charges
        assert db.scalars(select(UsageMeterEvent)).one().run_id == runs["knowledge"].run_id

    if case in ("lost", "revoke"):
        # Advance the local record, not the remote session. The generic repair
        # must not replay tools or invent a knowledge charge.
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
            assert not db.scalars(select(CreditLedgerEntry)).all()
            assert db.scalars(select(UsageMeterEvent)).one().run_id != run.run_id
        assert len(offline.events) == 3

    if zhipu and not dispatch:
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
            price = 5 if signed else 20
            assert sorted(entry.ai_credit_delta for entry in entries) == (
                [-price] if accepted else []
            )
            assert all(
                (entry.run_id == managed_id) == (entry.ai_credit_delta == -price)
                for entry in entries
            )
