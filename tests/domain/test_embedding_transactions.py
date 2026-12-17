"""Synthetic frozen rate, actual run/budget/ledger; no remote transport."""

import json
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select, text

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.providers.siliconflow import VL_MODEL, SiliconFlowProviderAdapter
from app.core.db import get_session, init_schema
from app.core.models import (
    Account,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
    UsageMeterEvent,
)
from app.domain.runtime.service import RuntimeService
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_BASE_URL as ORIGIN,
)
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_CONNECTION_ID as SLOT,
)
from tests.domain.test_native_call_metering import RUN_ID, seed_metering_run
from tests.domain.test_provider_budget_postgres import disposable_pg_schema  # noqa: F401


@pytest.fixture(params=["sqlite", "pg"])
def vector_db(request, tmp_path):
    url = (
        request.getfixturevalue("disposable_pg_schema")
        if request.param == "pg"
        else f"sqlite+pysqlite:///{tmp_path}/embed.db"
    )
    init_schema(url)
    seed_metering_run(url)
    with get_session(url) as db:
        row = ProviderConnection(
            connection_id=SLOT,
            provider_type="siliconflow",
            base_url=ORIGIN,
            enabled=True,
            display_name="fixture",
            source_role="execution_source",
            status="ready",
            secret_ciphertext="synthetic",
            config_json={
                "provider_id": "siliconflow",
                "kind": "siliconflow",
                "model_ids": [VL_MODEL],
                "site_knowledge_model_id": VL_MODEL,
                "dimensions": 4096,
                "metric": "COSINE",
                "capability_ids": ["embedding"],
            },
        )
        db.add(row)
        db.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={"providers": {"siliconflow": {"daily_cny": 1, "monthly_cny": 5}}},
            )
        )
        run = db.get(RunRecord, RUN_ID)
        run.ability_name = SITE_KNOWLEDGE_SYNC_ABILITY
        run.status = "running"
        run.execution_kind = "site_knowledge"
        run.policy_json = {
            "embedding_price_cny": {
                "unit": "per_million_tokens_cny",
                "source": "operator_embedding_price_cny",
                "revision": "test",
                "price_input": 2,
                "max_input_tokens": 2048,
                "route": provider_connection_route(row).identity,
                "model_id": VL_MODEL,
            }
        }
        db.commit()
    return url, row


def adapter(row, reply):
    provider = SiliconFlowProviderAdapter(api_key="fixture", transport=httpx.MockTransport(reply))
    provider.connection_route = provider_connection_route(row)
    provider.provider_connection_id = SLOT
    return provider


def segment():
    return ProviderExecutionRequest(
        run_id=RUN_ID,
        site_id="site_alpha",
        ability_name=SITE_KNOWLEDGE_SYNC_ABILITY,
        profile_id="site-knowledge.managed",
        execution_kind="embedding",
        model_id=VL_MODEL,
        instance_id="siliconflow-site-knowledge-embedding",
        endpoint_variant="embeddings",
        trace_id="test",
        input_payload={"text": "same"},
        policy={},
        timeout_ms=1000,
    )


def test_segments(vector_db, monkeypatch):
    url, row = vector_db
    sent = []

    def reply(request):
        with get_session(url) as obs:
            if url.startswith("sqlite"):
                obs.execute(text("BEGIN IMMEDIATE"))
            else:
                for model in (Site, Account, RunRecord, ProviderBudgetClaim):
                    obs.scalar(select(model).with_for_update(nowait=True))
            assert obs.query(ProviderBudgetClaim).filter_by(status="claimed").count() == 2
        sent.append(json.loads(request.content)["input"])
        if len(sent) == 3:
            raise httpx.ReadTimeout("mock")
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * 4096}],
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 5} if len(sent) != 2 else {},
            },
        )

    provider = adapter(row, reply)
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service

    def send(req):
        return svc.execute_embedding_segment(database_url=url, request=req)

    first = segment()
    send(first)
    for replay in (first, replace(first, input_payload={"text": "different"})):
        with pytest.raises(ProviderExecutionError):
            send(replay)
    send(replace(first, budget_attempt_id="second"))
    with pytest.raises(ProviderExecutionError, match="timeout"):
        send(replace(first, budget_attempt_id="third"))

    def crash(**kwargs):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(svc.usage_recorder, "record_provider_call_usage", crash)
    fourth = replace(first, budget_attempt_id="fourth")
    with pytest.raises(RuntimeError, match="interrupted"):
        send(fourth)
    with pytest.raises(ProviderExecutionError):
        send(fourth)
    assert sent == ["same"] * 4
    with get_session(url) as db:
        assert db.query(ProviderCallRecord).count() == 3
        assert db.query(ProviderBudgetClaim).filter_by(status="claimed").count() == 2
        assert (
            db.query(ProviderBudgetClaim).filter_by(status="reconciled", actual_cost=None).count()
            == 4
        )
        assert list(
            db.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        ) == [0.00001]


def test_zero_and_drift(vector_db):
    url, row = vector_db
    sent = []

    def reply(request):
        sent.append(1)
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [1] * 4096}],
                "model": VL_MODEL,
                "usage": {"prompt_tokens": 3},
            },
        )

    provider = adapter(row, reply)
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    with get_session(url) as db:
        run = db.get(RunRecord, RUN_ID)
        quote = run.policy_json["embedding_price_cny"]
        for rate in (False, None, 0, 2):
            run.policy_json = {"embedding_price_cny": {**quote, "price_input": rate}}
            db.commit()
            if type(rate) is int and rate == 0:
                svc.execute_embedding_segment(database_url=url, request=segment())
            else:
                with pytest.raises(ProviderExecutionError):
                    svc.execute_embedding_segment(database_url=url, request=segment())
        assert sent == [1]
        assert list(
            db.scalars(
                select(UsageMeterEvent.quantity).where(UsageMeterEvent.meter_key == "cost_cny")
            )
        ) == [0]


def test_old_receipt_and_wrong_route_are_not_permission(vector_db):
    url, row = vector_db
    provider = adapter(row, lambda _: pytest.fail("not authorized"))
    svc = RuntimeService(url, providers={"siliconflow": provider}).provider_execution_service
    req = segment()
    provider.provider_connection_id = "other"
    with pytest.raises(ProviderExecutionError, match="route"):
        svc.execute_embedding_segment(database_url=url, request=req)
    provider.provider_connection_id = SLOT
    with get_session(url) as db:
        setting = db.get(ServiceSetting, "provider_account_spend_budget")
        original = setting.config_json
        setting.config_json = {"providers": {"siliconflow": {"daily_usd": 1, "monthly_usd": 5}}}
        db.commit()
        guard = svc.native_guard()
        run = db.get(RunRecord, RUN_ID)
        guard.reserve_legacy(
            session=db, run=run, provider_id="siliconflow", model_id=VL_MODEL, request=req
        )
        db.commit()
        setting.config_json = original
        db.commit()
    with pytest.raises(ProviderExecutionError):
        svc.execute_embedding_segment(database_url=url, request=req)
    with get_session(url) as db:
        assert [x.unit for x in db.scalars(select(ProviderBudgetClaim))] == ["USD", "USD"]
