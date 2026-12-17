from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.queue.in_memory import InMemoryRuntimeQueue
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import (
    SITE_STATUS_INACTIVE,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
    Site,
    UsageMeterEvent,
)
from app.core.services import CloudServices
from app.domain.catalog.service import CatalogService
from app.domain.commercial.service import CommercialService
from app.domain.image_sources import service as image_source_service
from app.domain.image_sources.service import (
    ImageSourceExecutionResult,
    ImageSourceProviderError,
    ImageSourceProviderUsage,
    ImageSourceService,
    PixabayImageSourceProvider,
    UnsplashImageSourceProvider,
)
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
)
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from app.domain.runtime.provider_execution import (
    RuntimeProviderExecutionService,
)
from app.domain.site_knowledge.service import SiteKnowledgeService
from tests.conftest import (
    TEST_ADMIN_SESSION_SECRET,
    TEST_PORTAL_JWT_SECRET,
    bind_fixture_provider_route,
    build_auth_headers,
    merge_json_headers,
    seed_openai_model_allowlist,
    seed_site_auth,
    seed_text_pricing,
    seed_verified_text_model_evidence,
)

# Synthetic prices only, never provider defaults.
_PRICES = {"pexels": 0, "pixabay": 1e-9, "unsplash": 0.03}


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'image-source.sqlite3'}"


def _build_client(
    tmp_path: Path,
    *,
    providers: dict[str, Any] | None = None,
    settings_overrides: dict[str, Any] | None = None,
) -> tuple[str, TestClient]:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    if providers:
        CatalogService(database_url, providers=providers).refresh_catalog()
    seed_site_auth(
        database_url,
        site_id="site_alpha",
        scopes=["runtime:execute", "runtime:read"],
    )
    settings_kwargs = {
        "project_name": "Npcink AI Cloud Image Source Test",
        "environment": "test",
        "database_url": database_url,
        "redis_url": "redis://localhost:6379/0",
        "admin_session_secret": TEST_ADMIN_SESSION_SECRET,
        "portal_jwt_secret": TEST_PORTAL_JWT_SECRET,
        "image_source_provider": "unsplash",
        "image_source_unsplash_access_key": "placeholder-unsplash-key",
        "image_source_pixabay_api_key": None, "image_source_pexels_api_key": None,
    }
    settings_kwargs.update(settings_overrides or {})
    settings = Settings(_env_file=None, **settings_kwargs)
    admin = ProviderConnectionAdminService(database_url, settings)
    for key in _PRICES:
        field = "access_key" if key == "unsplash" else "api_key"
        credential = getattr(settings, f"image_source_{key}_{field}")
        if credential:
            admin.save_connection({
                "connection_id": f"image_{key}", "provider_id": key, "display_name": key,
                "provider_type": "image_source_provider", "enabled": True,
                "base_url": getattr(settings, f"image_source_{key}_base_url"),
                "credential": credential, "capability_ids": ["image_source"],
                "runtime_profile_ids": ["image-source.managed"],
                "config": {"provider_mode": settings.image_source_provider,
                           "query_price_cny": {"unit": "CNY/query", "amount": _PRICES[key], "provider_id": key,
                                               "base_url": getattr(settings, f"image_source_{key}_base_url").rstrip("/")}},
            }, operation="create")
    with get_session(database_url) as session:
        session.add(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
            setting_kind="runtime", enabled=True, status="ready",
            config_json={"require_provider_configuration": not providers,
                         "providers": {key: {"daily_cny": 1, "monthly_cny": 1} for key in _PRICES}},
        ))
        session.commit()
    client = TestClient(
        create_app(
            CloudServices(
                settings=settings,
                providers=providers or {},
                runtime_queue=InMemoryRuntimeQueue(),
            )
        )
    )
    return database_url, client


def _payload(input_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    input_payload: dict[str, Any] = {
        "contract_version": "image_source_cloud_request.v1",
        "query": "wordpress editorial hero image",
        "provider": "unsplash",
        "provider_origin": "cloud",
        "per_page": 2,
        "orientation": "landscape",
        "purpose": "featured_image_reference",
        "candidate_contract": "image_candidate.v1",
        "direct_wordpress_write": False,
    }
    input_payload.update(input_overrides or {})
    return {
        "ability_name": "npcink-toolbox/search-image-source",
        "contract_version": "image_source_cloud_request.v1",
        "execution_pattern": "step_offload",
        "data_classification": "public_reference_media",
        "storage_mode": "result_only",
        "timeout_seconds": 20,
        "retry_max": 0,
        "retention_ttl": 3600,
        "input": input_payload,
        "policy": {"allow_fallback": True},
    }


def test_image_source_prompt_plan_requires_localized_chinese_prompt() -> None:
    base_candidate = {
        "id": "candidate-1",
        "label": "Editorial workspace",
        "prompt": "Create a quiet editorial workspace.",
    }

    missing = image_source_service._normalize_llm_prompt_plan(
        {"status": "ready", "prompt_candidates": [base_candidate]}
    )
    english_only = image_source_service._normalize_llm_prompt_plan(
        {
            "status": "ready",
            "prompt_candidates": [
                {**base_candidate, "localized_prompt": "Create a quiet workspace."}
            ],
        }
    )
    localized = image_source_service._normalize_llm_prompt_plan(
        {
            "status": "ready",
            "prompt_candidates": [
                {**base_candidate, "localized_prompt": "生成一张安静的编辑工作空间配图。"}
            ],
        }
    )

    assert missing["prompt_candidates"] == []
    assert english_only["prompt_candidates"] == []
    assert localized["prompt_candidates"][0]["localized_prompt"] == (
        "生成一张安静的编辑工作空间配图。"
    )


def _execute(
    client: TestClient,
    payload: dict[str, Any],
    *,
    idempotency_key: str = "image-source-idem",
    nonce: str | None = None,
) -> Any:
    body = json.dumps(payload).encode("utf-8")
    headers = merge_json_headers(
        build_auth_headers(
            "POST",
            "/v1/runtime/execute",
            site_id="site_alpha",
            key_id="key_default",
            idempotency_key=idempotency_key,
            nonce=nonce or f"nonce-{idempotency_key}",
            trace_id="imagesource0000000000000000000",
            body=body,
        )
    )
    return client.post("/v1/runtime/execute", content=body, headers=headers)


class PromptPlannerProvider(OpenAIProviderAdapter):
    def __init__(self) -> None:
        super().__init__(sample_catalog_profile="free-gpt55")
        self.requests: list[ProviderExecutionRequest] = []

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.requests.append(request)
        return ProviderExecutionResult(
            output={
                "output_text": json.dumps(
                    {
                        "prompt_candidates": [
                            {
                                "id": "llm_editorial_scene",
                                "label": "LLM editorial scene",
                                "direction_type": "editorial_scene",
                                "visual_strategy": "Use related site evidence as context.",
                                "reason": "Fits the selected paragraph because it turns answer quality planning into a reviewable editorial scene.",
                                "prompt": (
                                    "Create an original editorial image about answer "
                                    "quality planning, using a desk with research notes "
                                    "and decision paths. No visible text, letters, "
                                    "numbers, logos, watermarks, screenshots, UI panels, "
                                    "or copied article wording."
                                ),
                                "localized_prompt": (
                                    "生成一张关于回答质量规划的原创编辑配图，使用带有研究笔记和决策路径的书桌场景，"
                                    "不出现可读文字、Logo、水印、截图或界面面板。"
                                ),
                            }
                        ]
                    }
                )
            },
            latency_ms=31,
            tokens_in=45,
            tokens_out=55,
            cost=0.0,
        )


def _stock_candidate(
    provider: str,
    index: int,
    *,
    source_url: str | None = None,
    width: int = 1600,
    height: int = 900,
) -> dict[str, Any]:
    return {
        "contract_version": "image_candidate.v1",
        "id": f"{provider}-photo-{index}",
        "provider": provider,
        "provider_origin": "cloud",
        "source_type": "stock",
        "download_url": f"https://images.example.test/{provider}/{index}.jpg",
        "thumbnail_url": f"https://images.example.test/{provider}/{index}-thumb.jpg",
        "source_url": source_url or f"https://{provider}.example.test/photos/{index}",
        "width": width,
        "height": height,
        "license_review_status": "required",
        "requires_human_license_review": True,
        "warnings": ["Review provider license before adoption."],
        "provenance": {
            "provider": provider,
            "provider_origin": "cloud",
            "source_type": "stock",
        },
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }


def test_cloud_managed_image_source_executes_and_records_provider_usage(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    database_url, client = _build_client(tmp_path)
    provider_run_ids: list[str] = []

    def fake_search(
        self: UnsplashImageSourceProvider,
        *,
        query: str,
        options: dict[str, Any],
        site_id: str,
        run_id: str,
    ) -> ImageSourceExecutionResult:
        provider_run_ids.append(run_id)
        assert query == "wordpress editorial hero image"
        assert options["orientation"] == "landscape"
        return ImageSourceExecutionResult(
            result_json={
                "artifact_type": "image_source_candidates",
                "composition_role": "image_source_candidates",
                "status": "ready",
                "provider": "npcink_ai_cloud",
                "provider_mode": "unsplash",
                "candidate_contract_version": "image_candidate.v1",
                "query_hash": "hash-only",
                "query_chars": len(query),
                "active_sources": [{"provider": "unsplash", "count": 1}],
                "provider_errors": [],
                "images": [
                    {
                        "contract_version": "image_candidate.v1",
                        "id": "unsplash-photo-1",
                        "provider": "unsplash",
                        "provider_origin": "cloud",
                        "source_type": "stock",
                        "download_url": "https://images.unsplash.com/photo-1",
                        "thumbnail_url": "https://images.unsplash.com/photo-1-thumb",
                        "source_url": "https://unsplash.com/photos/photo-1",
                        "license_review_status": "required",
                        "requires_human_license_review": True,
                        "warnings": ["Review provider license before adoption."],
                        "provenance": {
                            "provider": "unsplash",
                            "provider_origin": "cloud",
                            "source_type": "stock",
                        },
                        "write_posture": "suggestion_only",
                        "direct_wordpress_write": False,
                    }
                ],
                "candidates": [],
                "handoff": {
                    "candidate_contract": "image_candidate.v1",
                    "final_writes": "core_proposal_required",
                    "direct_wordpress_write": False,
                },
                "write_posture": "suggestion_only",
                "direct_wordpress_write": False,
            },
            usage=ImageSourceProviderUsage(
                provider_id="unsplash",
                model_id="image-source-search",
                instance_id="cloud-managed",
                region="unspecified",
                latency_ms=9,
            ),
        )

    monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)

    response = _execute(client, _payload())

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["idempotent_replay"] is False
    assert data["provider_id"] == "image_source"
    assert data["provider_call_count"] == 1
    assert data["profile_id"] == "image-source.managed"
    assert data["execution_context"]["ability_family"] == "knowledge"
    assert data["execution_context"]["execution_pattern"] == "inline"
    assert data["execution_context"]["data_classification"] == "public_reference_media"
    result = data["result"]
    assert result["artifact_type"] == "image_source_candidates"
    assert result["candidate_contract_version"] == "image_candidate.v1"
    assert result["direct_wordpress_write"] is False
    assert result["handoff"]["final_writes"] == "core_proposal_required"
    candidate = result["images"][0]
    assert candidate["contract_version"] == "image_candidate.v1"
    assert candidate["source_type"] == "stock"
    assert candidate["provider_origin"] == "cloud"
    assert candidate["requires_human_license_review"] is True
    assert candidate["direct_wordpress_write"] is False
    assert "wordpress editorial hero image" not in json.dumps(result)

    # Use fresh signed nonces so these hit runtime idempotency, not auth replay protection.
    replay = _execute(client, _payload(), nonce="nonce-managed-replay")
    assert replay.status_code == 200
    replay_data = replay.json()["data"]
    assert replay_data["idempotent_replay"] is True
    assert replay_data["run_id"] == data["run_id"]
    assert replay_data["result"] == result

    conflict = _execute(client, _payload({"query": "Different request"}), nonce="nonce-conflict")
    assert conflict.status_code == 409
    assert conflict.json()["error_code"] == "runtime.idempotency_conflict"

    with get_session(database_url) as session:
        site = session.get(Site, "site_alpha")
        assert site is not None
        site.status = SITE_STATUS_INACTIVE
        session.commit()

    inactive = _execute(client, _payload(), nonce="nonce-inactive")
    assert inactive.status_code == 403
    assert inactive.json()["error_code"] == "auth.site_inactive"
    assert provider_run_ids == [data["run_id"]]

    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert list(session.scalars(select(RunRecord.run_id))) == [run.run_id]
        assert run.site_id == "site_alpha"
        assert run.status == "succeeded"
        assert run.input_json == {}
        assert run.execution_pattern == "step_offload"
        provider_calls = list(
            session.scalars(
                select(ProviderCallRecord).where(ProviderCallRecord.run_id == run.run_id)
            )
        )
        assert [call.provider_id for call in provider_calls] == ["unsplash"]
        meter_events = list(
            session.scalars(
                select(UsageMeterEvent)
                .where(UsageMeterEvent.run_id == run.run_id)
                .order_by(UsageMeterEvent.id.asc())
            )
        )
        assert [event.meter_key for event in meter_events] == [
            "runs",
            "provider_calls",
            "cost_cny",
        ]
        assert meter_events[0].dedupe_key == f"run:{run.run_id}:runs"
        assert meter_events[0].payload_json["status"] == "running"
        assert all(event.ability_family == "knowledge" for event in meter_events)


@pytest.mark.parametrize(("mode", "requested", "configured", "expected"), [
    ("single", "auto", "auto", "pexels"),
    ("single", "cloud", "auto", "pexels"),
    ("single", "cloud", "unsplash", "unsplash"),
    ("single", "auto", "pixabay", "pixabay"),
    ("single", "unsplash", "unsplash", "unsplash"),
    ("blocked", "pexels", "disabled", None),
    ("blocked", "auto", "disabled", None),
    ("blocked", "pexels", "pixabay", None),
    ("invalid", "unknown", "auto", None),
    ("no-key", "auto", "auto", None),
    ("no-key", "cloud", "auto", None),
    ("other-only", "unsplash", "auto", "unsplash"),
    ("no-key", "pexels", "auto", None),
    ("denied", "cloud", "auto", None),
    ("denied", "pexels", "auto", None),
    ("failed", "auto", "auto", "pexels"),
    ("timeout", "pixabay", "auto", "pixabay"),
    ("unexpected", "unsplash", "auto", "unsplash"),
    ("malformed", "unsplash", "auto", "unsplash"),
    ("over-limit", "unsplash", "auto", None),
    ("empty", "unsplash", "auto", "unsplash"),
])
@pytest.mark.parametrize("latency_mode", ["fast_first", "complete"])
def test_image_source_single_dispatch_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, requested: str,
    configured: str, expected: str | None, latency_mode: str,
) -> None:
    _assert_image_source_dispatch(
        tmp_path, monkeypatch, mode, selected=requested, latency_mode=latency_mode,
        configured_provider=configured, expected=expected,
    )


@pytest.mark.parametrize("provider", ["pexels", "unsplash", "pixabay"])
@pytest.mark.parametrize("latency_mode", ["fast_first", "complete"])
def test_image_source_explicit_provider_dispatches_only_selected_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, latency_mode: str,
) -> None:
    _assert_image_source_dispatch(
        tmp_path, monkeypatch, "single", selected=provider, latency_mode=latency_mode,
        configured_provider="auto", expected=provider,
    )


def _assert_image_source_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, *,
    selected: str, latency_mode: str, configured_provider: str, expected: str | None,
) -> None:
    # Obsolete deployments may still export this setting; it must not select a source.
    monkeypatch.setenv("NPCINK_CLOUD_IMAGE_SOURCE_AUTO_STRATEGY", "parallel")
    database_url, client = _build_client(tmp_path, settings_overrides={
        "image_source_provider": configured_provider,
        "image_source_unsplash_access_key": "fixture", "image_source_pixabay_api_key": "fixture",
        "image_source_pexels_api_key": "" if mode in {"no-key", "other-only"} else "fixture",
        "image_source_timeout_seconds": 12.0,
        **{f"image_source_{key}_base_url": f"https://{key}.invalid"
           for key in ("unsplash", "pixabay", "pexels")},
    })
    assert not hasattr(client.app.state.services.settings, "image_source_auto_strategy")
    accepted = {expected} if expected else set()
    # Other sources remain eligible even when Pexels is denied or unavailable.
    if mode in {"denied", "over-limit"}:
        with get_session(database_url) as session:
            budget = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
            budget.config_json = {"providers": {"unsplash": {"daily_cny": 0.01, "monthly_cny": 1}}}
            session.commit()
    sent: list[str] = []

    def send(request: httpx.Request) -> httpx.Response:
        assert request.extensions["timeout"]["read"] == (4.0 if latency_mode == "fast_first" else 12.0)
        provider = request.url.host.split(".")[0]
        assert request.url.host == f"{provider}.invalid" and request.method == "GET"
        if provider == "pixabay":
            assert request.url.params["key"] == "fixture"
            assert request.url.params["safesearch"] == "true"
            assert "authorization" not in request.headers
        else:
            assert request.headers["authorization"] == (
                "Client-ID fixture" if provider == "unsplash" else "fixture"
            )
            assert "key" not in request.url.params
        with get_session(database_url) as observer:
            rows = list(observer.scalars(select(ProviderBudgetClaim)))
            assert len(rows) == 2 and all(row.status == "claimed" for row in rows)
        sent.append(provider)
        if mode == "timeout":
            raise httpx.ReadTimeout("offline")
        if mode == "unexpected":
            raise RuntimeError("unexpected adapter failure")
        if mode == "failed":
            return httpx.Response(503, json={"message": "offline"})
        if mode == "malformed":
            return httpx.Response(200, json={"results": None})
        if mode == "empty":
            return httpx.Response(200, json={"results": []})
        asset = f"https://example.com/{provider}/image.jpg"
        page = f"https://example.com/{provider}/1"
        image = {"id": 1, "width": 1600, "height": 1200, "imageWidth": 1600, "imageHeight": 1200}
        return httpx.Response(200, json={
            "results": [{**image, "urls": {"regular": asset}, "links": {"html": page}}],
            "hits": [{**image, "largeImageURL": asset, "previewURL": asset, "pageURL": page}],
            "photos": [{**image, "url": page, "src": {"large": asset, "medium": asset}}],
        })

    original_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original_client(
        transport=httpx.MockTransport(send), **kwargs,
    ))
    payload = _payload({"provider": selected, "latency_mode": latency_mode})
    try:
        data = _execute(client, payload).json()["data"]
        replay = _execute(client, payload, nonce="image-budget-repeat").json()["data"]
        assert replay["idempotent_replay"] and replay["run_id"] == data["run_id"]
        assert sorted(sent) == sorted(accepted)
        if mode in {"single", "empty", "other-only"}:
            assert data["status"] == "succeeded"
            result = data["result"]
            assert result["requested_provider_mode"] == selected
            assert result["provider_mode"] == result["resolved_provider"] == expected
            assert result["resolved_providers"] == [expected]
            assert "auto_strategy" not in result
            assert [attempt["provider"] for attempt in result["provider_attempts"]] == [expected]
            if mode == "empty":
                assert result["images"] == []
            else:
                candidate, = result["images"]
                assert candidate["provider"] == candidate["provenance"]["provider"] == expected
                assert candidate["requires_human_license_review"]
                assert not candidate["direct_wordpress_write"]
        else:
            assert data["status"] == "failed"
            assert data["error_code"] == {
                "failed": "provider.upstream_error", "no-key": "image_source.pexels_key_missing",
                "denied": "provider.budget_configuration_missing",
                "over-limit": "provider.budget_exceeded",
                "timeout": "provider.timeout",
                "unexpected": "provider.upstream_error",
                "malformed": "provider.invalid_response",
                "blocked": "image_source.provider_not_configured",
                "invalid": "image_source.invalid_input",
            }[mode]
    finally:
        client.close()
    with get_session(database_url) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(accepted)
        assert {(row.provider_id, row.period_kind) for row in claims} == {
            (provider, period) for provider in accepted for period in ("day", "month")
        }
        assert all(row.unit == "CNY" and row.reserved_cost == float(_PRICES[row.provider_id]) for row in claims)
        uncertain = mode in {"failed", "timeout", "unexpected", "malformed"}
        expected_actual = None if uncertain or not expected else float(_PRICES[expected])
        assert all(row.actual_cost == expected_actual and row.status == "reconciled" for row in claims)
        counters = list(session.scalars(select(ProviderBudgetCounter)))
        if accepted:
            assert len(counters) == 2
        assert all(row.unit == "CNY" and row.reserved_cost == (
            float(_PRICES[row.provider_id]) if accepted else 0
        ) for row in counters)
        amounts = list(session.scalars(select(UsageMeterEvent).where(UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]))))
        assert [(row.meter_key, row.quantity, row.currency) for row in amounts] == (
            [] if expected_actual is None else [("cost_cny", expected_actual, "CNY")]
        )
        calls = list(session.scalars(select(ProviderCallRecord)))
        assert len(calls) == int(bool(accepted))
        credits = sorted((row.source_type, row.ai_credit_delta) for row in session.scalars(
            select(CreditLedgerEntry),
        ))
        assert credits == ([('image_recommendation', -3.0)] if accepted else []) + [('runs', -1.0)]
        if calls:
            assert calls[0].provider_id in accepted
            assert calls[0].cost == 0
            assert not calls[0].fallback_used
            if uncertain:
                assert calls[0].error_code == data["error_code"]


@pytest.mark.parametrize("override", [{"amount": False}, {"unit": "USD/query"}, {"provider_id": "pexels"}])
def test_image_source_connection_rejects_invalid_price(tmp_path: Path, override: dict[str, Any]) -> None:
    url, client = _build_client(tmp_path)
    admin = ProviderConnectionAdminService(url, client.app.state.services.settings)
    try:
        row, = admin.list_connections()["connections"]
        quote = row["config"]["query_price_cny"]
        with pytest.raises(ProviderConnectionAdminError, match="CNY/query"):
            admin.save_connection({**row, "config": {"query_price_cny": {**quote, **override}}}, operation="update")
        assert admin.list_connections()["connections"][0]["config"]["query_price_cny"] == quote
    finally:
        client.close()


@pytest.mark.parametrize("bad", [None, False, "0", -1, 1e-10, "wrong-unit", "mixed", "missing",
                                  "disabled", "wrong-endpoint", "diagnostic", "USD", "no-budget"])
def test_source_query_requires_bound_native_quote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: Any,
) -> None:
    database_url, client = _build_client(tmp_path)
    send = Mock()
    monkeypatch.setattr(UnsplashImageSourceProvider, "_request_json", send)
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, "image_unsplash")
        assert row
        config = dict(row.config_json)
        if bad == "missing":
            config.pop("query_price_cny")
        elif bad == "mixed":
            config["cost_per_query"] = 0
        elif bad == "disabled":
            row.enabled = False
        elif bad == "diagnostic":
            row.source_role = "diagnostic_source"
        elif bad == "wrong-endpoint":
            row.base_url = "https://different.invalid"
        elif bad in ("USD", "no-budget"):
            budget = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
            budget.enabled = bad != "no-budget"
            budget.config_json = {"providers": {"unsplash": {"daily_usd": 1, "monthly_usd": 1}}}
        else:
            config["query_price_cny"] = {**config["query_price_cny"], **(
                {"unit": "USD/query"} if bad == "wrong-unit" else {"amount": bad}
            )}
        row.config_json = config
        session.commit()
    try:
        # Caller-supplied prices are never trusted, even if they look like the valid connection quote.
        assert _execute(client, _payload({"query_price_cny": {
            "unit": "CNY/query", "amount": 0, "provider_id": "unsplash", "base_url": "https://api.unsplash.com",
        }})).json()["data"]["status"] == "failed"
        send.assert_not_called()
        with get_session(database_url) as session:
            assert not session.scalar(select(ProviderCallRecord))
            assert not session.scalar(select(ProviderBudgetClaim))
    finally:
        client.close()


def test_source_settlement_failure_never_redispatches_or_uses_legacy_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, client = _build_client(tmp_path)
    settle = Mock(side_effect=ProviderExecutionError("provider.settlement_failed", "offline", retryable=False))
    send = Mock(return_value={"results": []})
    monkeypatch.setattr(CommercialService, "record_provider_call_usage", settle)
    monkeypatch.setattr(UnsplashImageSourceProvider, "_request_json", send)
    try:
        data = _execute(client, _payload()).json()["data"]
        assert data["status"] == "failed" and data["error_code"] == "provider.settlement_failed"
        assert _execute(client, _payload(), nonce="settlement-replay").json()["data"]["idempotent_replay"]
        send.assert_called_once()
        settle.assert_called_once()
        with get_session(database_url) as session:
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2 and all(row.status == "claimed" for row in claims)
            assert not session.scalar(select(ProviderCallRecord))
    finally:
        client.close()


@pytest.mark.parametrize("legacy", [False, True])
def test_image_source_existing_receipt_cannot_replay_with_another_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy: bool,
) -> None:
    database_url, client = _build_client(tmp_path, settings_overrides={
        "image_source_provider": "auto", "image_source_pixabay_api_key": "fixture",
    })
    try:
        settings = client.app.state.services.settings
        payload = _payload()
        run = RunRecord(run_id="image-same-run", site_id="site_alpha", execution_kind="image_source",
                        channel="wordpress", status="running", trace_id="image-same-run",
                        ability_name=payload["ability_name"], profile_id="image-source.managed")
        run.contract_version = payload["contract_version"]
        sent: list[str] = []

        def fake_search(self: Any, **_: Any) -> ImageSourceExecutionResult:
            sent.append(self.provider_id)
            return ImageSourceExecutionResult({}, self._usage(0))

        monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)
        monkeypatch.setattr(PixabayImageSourceProvider, "search", fake_search)
        with get_session(database_url) as session:
            session.add(run)
            session.commit()
            budgets = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
            if legacy:
                budgets.config_json = {"providers": {"unsplash": {"daily_usd": 1, "monthly_usd": 1}}}
                session.commit()
            kwargs = dict(repository=RuntimeRepository(session), run=run, execution=RuntimeProviderExecutionService(
                usage_recorder=CommercialService(database_url), budget_guard=ProviderBudgetService(),
            ))
            service = ImageSourceService(settings)
            if legacy:
                ProviderBudgetService().claim_for_dispatch(
                    session=session, run=run, provider_id="unsplash", model_id="image-source-search",
                    request=ProviderExecutionRequest(
                        run_id=run.run_id, site_id=run.site_id, ability_name=run.ability_name,
                        profile_id=run.profile_id, execution_kind=run.execution_kind,
                        model_id="image-source-search", instance_id="cloud-managed",
                        endpoint_variant="unsplash", trace_id=run.run_id, input_payload={},
                        policy={}, timeout_ms=0,
                    ),
                )
            else:
                service.execute(input_payload=payload["input"], **kwargs)
            session.commit()
            budgets.enabled = False
            session.commit()
            with pytest.raises(ImageSourceProviderError) as error:
                service.execute(input_payload={**payload["input"], "provider": "pixabay"}, **kwargs)
            assert error.value.error_code == "provider.budget_dispatch_replayed"
            assert error.value.usage is None
            session.commit()
            assert sent == ([] if legacy else ["unsplash"])
            assert len(list(session.scalars(select(ProviderBudgetClaim)))) == 2
    finally:
        client.close()


def test_image_source_preserves_sensitive_request_classification(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    database_url, client = _build_client(tmp_path)

    def fake_search(
        self: UnsplashImageSourceProvider,
        *,
        query: str,
        options: dict[str, Any],
        site_id: str,
        run_id: str,
    ) -> ImageSourceExecutionResult:
        assert options["visual_context"]["selected_text"] == "Contact editor@example.com"
        return image_source_service._build_result(
            provider_id="unsplash",
            query=query,
            options=options,
            candidates=[
                {
                    "contract_version": "image_candidate.v1",
                    "id": "unsplash-photo-sensitive-context",
                    "provider": "unsplash",
                    "provider_origin": "cloud",
                    "source_type": "stock",
                    "download_url": "https://images.unsplash.com/photo-sensitive",
                    "thumbnail_url": "https://images.unsplash.com/photo-sensitive-thumb",
                    "source_url": "https://unsplash.com/photos/photo-sensitive",
                    "write_posture": "suggestion_only",
                    "direct_wordpress_write": False,
                }
            ],
            usage=ImageSourceProviderUsage(
                provider_id="unsplash",
                model_id="image-source-search",
                instance_id="cloud-managed",
                region="unspecified",
                latency_ms=6,
            ),
        )

    monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)

    payload = _payload(
        {
                    "visual_context": {
                "contract_version": "image_visual_brief_request.v1",
                "image_use": "featured_image",
                "selected_text": "Contact editor@example.com",
            }
        }
    )
    payload["data_classification"] = "pii"
    payload["storage_mode"] = "no_store"

    response = _execute(
        client,
        payload,
        idempotency_key="image-source-sensitive-context",
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["execution_context"]["data_classification"] == "pii"
    assert data["execution_context"]["storage_mode"] == "no_store"

    with get_session(database_url) as session:
        run = session.get(RunRecord, data["run_id"])
        assert run is not None
        assert run.data_classification == "pii"
        assert run.input_json == {}


def test_image_source_rejects_provider_keys_in_runtime_input(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)

    response = _execute(
        client,
        _payload({"provider_key": "user-supplied-provider-secret"}),
        idempotency_key="image-source-forbid-provider-key",
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "runtime.secret_input_detected"


def test_image_source_runtime_enriches_prompt_candidates_with_site_knowledge(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    _, client = _build_client(tmp_path)

    def fake_site_knowledge_execute(
        self: SiteKnowledgeService,
        *,
        site_id: str,
        ability_name: str,
        contract_version: str,
        input_payload: dict[str, Any],
        run_id: str,
    ) -> dict[str, Any]:
        assert site_id == "site_alpha"
        assert ability_name == "npcink-cloud/site-knowledge-search"
        assert contract_version == "site_knowledge_search.v1"
        assert input_payload["intent"] == "image_context"
        assert input_payload["current_post_id"] == 99
        assert "AEO focuses on answer quality" in input_payload["query"]
        return {
            "artifact_type": "site_knowledge_results",
            "composition_role": "site_knowledge_context",
            "status": "ready",
            "intent": "image_context",
            "evidence_gate": {
                "status": "passed",
                "min_score": 0.2,
                "required_sources": 1,
            },
            "rerank": {"status": "disabled", "provider": "disabled"},
            "results": [
                {
                    "post_id": 42,
                    "source_type": "post",
                    "title": "Answer engine optimization guide",
                    "url": "https://example.test/aeo-guide",
                    "score": 0.88,
                    "match_context": (
                        "AEO planning should turn a user question into a direct "
                        "answer, then clarify conditions and constraints."
                    ),
                }
            ],
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }

    def fake_search(
        self: UnsplashImageSourceProvider,
        *,
        query: str,
        options: dict[str, Any],
        site_id: str,
        run_id: str,
    ) -> ImageSourceExecutionResult:
        assert options["site_knowledge_context"]["status"] == "ready"
        assert options["site_knowledge_context"]["results"][0]["post_id"] == 42
        return image_source_service._build_result(
            provider_id="unsplash",
            query=query,
            options=options,
            candidates=[
                {
                    "contract_version": "image_candidate.v1",
                    "id": "unsplash-photo-knowledge",
                    "provider": "unsplash",
                    "provider_origin": "cloud",
                    "source_type": "stock",
                    "download_url": "https://images.unsplash.com/photo-knowledge",
                    "thumbnail_url": "https://images.unsplash.com/photo-knowledge-thumb",
                    "source_url": "https://unsplash.com/photos/photo-knowledge",
                    "write_posture": "suggestion_only",
                    "direct_wordpress_write": False,
                }
            ],
            usage=ImageSourceProviderUsage(
                provider_id="unsplash",
                model_id="image-source-search",
                instance_id="cloud-managed",
                region="unspecified",
                latency_ms=5,
            ),
        )

    monkeypatch.setattr(SiteKnowledgeService, "execute", fake_site_knowledge_execute)
    monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)

    response = _execute(
        client,
        _payload(
            {
                "visual_context": {
                    "contract_version": "image_visual_brief_request.v1",
                    "post_id": 99,
                    "image_use": "paragraph_image",
                    "selected_text": (
                        "AEO focuses on answer quality when a reader asks a clear question."
                    ),
                    "title": "SEO, AEO, and GEO for AI search",
                }
            }
        ),
        idempotency_key="image-source-site-knowledge",
    )

    assert response.status_code == 200
    result = response.json()["data"]["result"]
    assert result["visual_brief"]["site_context_status"] == "ready"
    assert result["visual_brief"]["site_context"]["evidence_refs"][0]["post_id"] == 42
    assert result["prompt_candidates"][0]["evidence_refs"][0]["title"] == (
        "Answer engine optimization guide"
    )
    assert "Answer engine optimization guide" in result["prompt_candidates"][0]["prompt"]


def test_image_source_zh_cn_returns_localized_display_fields(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    _, client = _build_client(tmp_path)

    def fake_search(
        self: UnsplashImageSourceProvider,
        *,
        query: str,
        options: dict[str, Any],
        site_id: str,
        run_id: str,
    ) -> ImageSourceExecutionResult:
        assert options["locale"] == "zh_CN"
        return image_source_service._build_result(
            provider_id="unsplash",
            query=query,
            options=options,
            candidates=[
                {
                    "contract_version": "image_candidate.v1",
                    "id": "unsplash-photo-zh-cn",
                    "provider": "unsplash",
                    "provider_origin": "cloud",
                    "source_type": "stock",
                    "download_url": "https://images.unsplash.com/photo-zh-cn",
                    "thumbnail_url": "https://images.unsplash.com/photo-zh-cn-thumb",
                    "source_url": "https://unsplash.com/photos/photo-zh-cn",
                    "write_posture": "suggestion_only",
                    "direct_wordpress_write": False,
                }
            ],
            usage=ImageSourceProviderUsage(
                provider_id="unsplash",
                model_id="image-source-search",
                instance_id="cloud-managed",
                region="unspecified",
                latency_ms=5,
            ),
        )

    monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)

    response = _execute(
        client,
        _payload(
            {
                "locale": "zh_CN",
                "visual_context": {
                    "contract_version": "image_visual_brief_request.v1",
                    "post_id": 99,
                    "image_use": "paragraph_image",
                    "selected_text": "AEO focuses on answer quality planning.",
                        "title": "SEO, AEO, and GEO for AI search",
                    },
            }
        ),
        idempotency_key="image-source-zh-cn-display",
    )

    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["message"] == "运行完成"

    result = envelope["data"]["result"]
    visual_brief = result["visual_brief"]
    assert visual_brief["localized_title"] == "可选配图方向"
    assert visual_brief["localized_summary"] == "已根据选中段落和文章上下文生成可审核的配图方向。"
    assert visual_brief["localized_intent"] == "把选中段落转译成编辑配图方向，不在图片中呈现原文。"
    assert visual_brief["site_context_status"] == "insufficient_evidence"
    assert visual_brief["rerank_status"] == "disabled"

    first_candidate = result["prompt_candidates"][0]
    assert first_candidate["label"] == "Editorial scene"
    assert first_candidate["reason"].startswith("Best when")
    assert first_candidate["prompt"].startswith("Create an original editorial image")
    assert first_candidate["localized_label"] == "特色图方向"
    assert first_candidate["localized_strategy"] == "用自然的编辑场景概括文章重点。"
    assert first_candidate["localized_reason"] == "适合需要一张可作为特色图的文章配图。"

    display_payload = {
        "visual_brief": {
            "title": visual_brief["localized_title"],
            "summary": visual_brief["localized_summary"],
            "intent": visual_brief["localized_intent"],
        },
        "prompt_candidates": [
            {
                "label": item["localized_label"],
                "strategy": item["localized_strategy"],
                "reason": item["localized_reason"],
            }
            for item in result["prompt_candidates"]
        ],
    }
    display_json = json.dumps(display_payload, ensure_ascii=False)
    assert "runtime executed" not in display_json
    assert "Workspace detail" not in display_json
    assert "Grounded workflow detail" not in display_json
    assert "Best when" not in display_json
    assert "insufficient_evidence" not in display_json
    assert "disabled" not in display_json


def test_image_source_fast_first_skips_heavy_enrichment_and_uses_short_query(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    planner_provider = PromptPlannerProvider()
    database_url, client = _build_client(
        tmp_path,
        providers={"openai": planner_provider},
    )
    _bind_planner(database_url, planner_provider)

    def fail_site_knowledge_execute(
        self: SiteKnowledgeService,
        *,
        site_id: str,
        ability_name: str,
        contract_version: str,
        input_payload: dict[str, Any],
        run_id: str,
    ) -> dict[str, Any]:
        raise AssertionError("fast-first image source requests must defer site knowledge")

    def fake_search(
        self: UnsplashImageSourceProvider,
        *,
        query: str,
        options: dict[str, Any],
        site_id: str,
        run_id: str,
    ) -> ImageSourceExecutionResult:
        assert options["latency_mode"] == "fast_first"
        assert options["site_knowledge_context"]["status"] == "deferred"
        assert options["llm_prompt_plan"]["status"] == "deferred"
        assert "Somnia Pro是一款售价598元" not in query
        assert len(query) <= 180
        assert "search strategy workspace" in query
        return image_source_service._build_result(
            provider_id="unsplash",
            query=query,
            options=options,
            candidates=[
                {
                    "contract_version": "image_candidate.v1",
                    "id": "unsplash-photo-fast-first",
                    "provider": "unsplash",
                    "provider_origin": "cloud",
                    "source_type": "stock",
                    "download_url": "https://images.unsplash.com/photo-fast-first",
                    "thumbnail_url": "https://images.unsplash.com/photo-fast-first-thumb",
                    "source_url": "https://unsplash.com/photos/photo-fast-first",
                    "write_posture": "suggestion_only",
                    "direct_wordpress_write": False,
                }
            ],
            usage=ImageSourceProviderUsage(
                provider_id="unsplash",
                model_id="image-source-search",
                instance_id="cloud-managed",
                region="unspecified",
                latency_ms=4,
            ),
        )

    monkeypatch.setattr(SiteKnowledgeService, "execute", fail_site_knowledge_execute)
    monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)

    response = _execute(
        client,
        _payload(
            {
                "query": (
                    "Somnia Pro是一款售价598元的Linear风格博客主题，"
                    "提供专栏、会员、积分、搜索和瀑布流体验。"
                ),
                "latency_mode": "fast_first",
                "enhancement_mode": "deferred",
                "visual_context": {
                    "contract_version": "image_visual_brief_request.v1",
                    "latency_mode": "fast_first",
                    "post_id": 99,
                    "image_use": "featured_image",
                    "manual_query": "SEO AI article workflow",
                    "title": "SEO, AEO, and GEO for AI search",
                    "selected_text": (
                        "AEO focuses on answer quality when a reader asks a clear question."
                    ),
                    "candidate_limits": {"max_site_context_results": 0},
                    "cloud_ai_steps": ["visual_brief"],
                },
            }
        ),
        idempotency_key="image-source-fast-first",
    )

    assert response.status_code == 200, response.text
    result = response.json()["data"]["result"]
    assert result["visual_brief"]["site_context_status"] == "deferred"
    assert result["visual_brief"]["llm_prompt_planner_status"] == "deferred"
    assert result["visual_brief"]["source_context"]["latency_mode"] == "fast_first"
    assert result["visual_brief"]["evidence_policy"]["use_site_knowledge_vectors"] is False
    assert planner_provider.requests == []

    with get_session(database_url) as session:
        run_id = response.json()["data"]["run_id"]
        provider_calls = list(
            session.scalars(
                select(ProviderCallRecord)
                .where(ProviderCallRecord.run_id == run_id)
                .order_by(ProviderCallRecord.id.asc())
            )
        )
    assert [call.provider_id for call in provider_calls] == ["unsplash"]


def _bind_planner(url: str, provider: OpenAIProviderAdapter, *, case: str = "priced") -> None:
    seed_openai_model_allowlist(url, model_ids=["gpt-5.5"])
    if case != "unverified":
        seed_verified_text_model_evidence(url)
    bind_fixture_provider_route(url, provider)
    with get_session(url) as session:
        setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        prices = setting.config_json["providers"]
        if case != "missing":
            session.delete(setting)
            session.flush()
            seed_text_pricing(
                session, ["openai-global-free-gpt55"],
                daily_cny=0.000001 if case == "over-limit" else 1,
            )
            session.flush()
            setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        setting.config_json = {"providers": {**prices, **setting.config_json["providers"]}}
        session.commit()


@pytest.mark.parametrize(
    "case", ["priced", "missing", "over-limit", "timeout", "automatic", "unverified"],
)
def test_signed_native_keyword_planning_is_not_a_second_stock_query(tmp_path, monkeypatch, case):
    sent = []

    def send(request):
        sent.append(request.method)
        if request.method == "POST":
            assert request.url.path == "/v1/responses"
            if case == "timeout":
                raise httpx.ReadTimeout("mock")
            assert json.loads(request.content)["max_output_tokens"] == 900
            return httpx.Response(200, json={"status": "completed", "output_text": "{}",
                                            "usage": {"input_tokens": 100, "output_tokens": 10}})
        return httpx.Response(200, json={"results": []})

    provider = OpenAIProviderAdapter(sample_catalog_profile="free-gpt55", transport=httpx.MockTransport(send))
    url, client = _build_client(tmp_path, providers={"openai": provider})
    _bind_planner(url, provider, case=case)
    provider.allow_http_without_api_key = True
    original_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original_client(**{**kw, "transport": httpx.MockTransport(send)}))
    payload = _payload({"generate_keywords": case != "automatic", "latency_mode": "complete"})
    data = _execute(client, payload).json()["data"]
    assert data["status"] == "succeeded", data
    assert _execute(client, payload, nonce="planner-repeat").json()["data"]["idempotent_replay"]
    dispatched = case in ("priced", "timeout")
    assert sent == (["POST", "GET"] if dispatched else ["GET"])
    with get_session(url) as session:
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        assert len(claims) == 2 * len(sent) and all(c.run_id == data["run_id"] and c.unit == "CNY" for c in claims)
        assert [c.actual_cost for c in claims if c.provider_id == "openai"] == (
            [None if case == "timeout" else 0.00028] * (2 if dispatched else 0)
        )
        assert len(list(session.scalars(select(ProviderCallRecord)))) == len(sent)
        assert [e.quantity for e in session.scalars(select(UsageMeterEvent).where(
            UsageMeterEvent.meter_key.in_(["cost", "cost_cny"]),
        ).order_by(UsageMeterEvent.id))] == ([0.00028] if case == "priced" else []) + [_PRICES["unsplash"]]
        assert [e.source_type for e in session.scalars(select(CreditLedgerEntry))].count("image_recommendation") == 1


def test_image_source_runtime_uses_llm_prompt_planner_when_text_profile_is_available(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    planner_provider = PromptPlannerProvider()
    database_url, client = _build_client(
        tmp_path,
        providers={"openai": planner_provider},
    )
    _bind_planner(database_url, planner_provider)

    def fake_site_knowledge_execute(
        self: SiteKnowledgeService,
        *,
        site_id: str,
        ability_name: str,
        contract_version: str,
        input_payload: dict[str, Any],
        run_id: str,
    ) -> dict[str, Any]:
        return {
            "artifact_type": "site_knowledge_results",
            "composition_role": "site_knowledge_context",
            "status": "ready",
            "intent": "image_context",
            "evidence_gate": {"status": "passed", "min_score": 0.2},
            "rerank": {"status": "disabled"},
            "results": [
                {
                    "post_id": 42,
                    "source_type": "post",
                    "title": "Answer quality planning",
                    "url": "https://example.test/answer-quality",
                    "score": 0.91,
                    "match_context": "Answer quality planning uses context, limits, and steps.",
                }
            ],
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }

    def fake_search(
        self: UnsplashImageSourceProvider,
        *,
        query: str,
        options: dict[str, Any],
        site_id: str,
        run_id: str,
    ) -> ImageSourceExecutionResult:
        assert options["llm_prompt_plan"]["status"] == "ready"
        return image_source_service._build_result(
            provider_id="unsplash",
            query=query,
            options=options,
            candidates=[
                {
                    "contract_version": "image_candidate.v1",
                    "id": "unsplash-photo-llm",
                    "provider": "unsplash",
                    "provider_origin": "cloud",
                    "source_type": "stock",
                    "download_url": "https://images.unsplash.com/photo-llm",
                    "thumbnail_url": "https://images.unsplash.com/photo-llm-thumb",
                    "source_url": "https://unsplash.com/photos/photo-llm",
                    "write_posture": "suggestion_only",
                    "direct_wordpress_write": False,
                }
            ],
            usage=ImageSourceProviderUsage(
                provider_id="unsplash",
                model_id="image-source-search",
                instance_id="cloud-managed",
                region="unspecified",
                latency_ms=5,
            ),
        )

    monkeypatch.setattr(SiteKnowledgeService, "execute", fake_site_knowledge_execute)
    monkeypatch.setattr(UnsplashImageSourceProvider, "search", fake_search)

    response = _execute(
        client,
        _payload(
            {
                "locale": "zh_CN",
                    "visual_context": {
                        "contract_version": "image_visual_brief_request.v1",
                        "post_id": 99,
                        "image_use": "paragraph_image",
                        "selected_text": "AEO focuses on answer quality planning.",
                        "title": "SEO, AEO, and GEO for AI search",
                        "query_intent": {"generate_keywords": True},
                    },
            }
        ),
        idempotency_key="image-source-llm-planner",
    )

    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["message"] == "运行完成"
    result = envelope["data"]["result"]
    assert result["visual_brief"]["llm_prompt_planner"]["status"] == "ready"
    assert result["visual_brief"]["localized_title"] == "可选配图方向"
    assert result["prompt_candidates"][0]["source"] == "cloud_llm_prompt_planner"
    assert result["prompt_candidates"][0]["planner_profile_id"] == "text.free-gpt55"
    assert result["prompt_candidates"][0]["direction_type"] == "editorial_scene"
    assert "selected paragraph" in result["prompt_candidates"][0]["reason"]
    assert "answer quality planning" in result["prompt_candidates"][0]["prompt"]
    assert "回答质量规划" in result["prompt_candidates"][0]["localized_prompt"]
    assert result["prompt_candidates"][0]["localized_label"] == "特色图方向"
    assert result["prompt_candidates"][0]["localized_reason"] == (
        "适合需要一张可作为特色图的文章配图。"
    )
    assert planner_provider.requests
    assert planner_provider.requests[0].profile_id == "text.free-gpt55"
    assert planner_provider.requests[0].execution_kind == "text"

    with get_session(database_url) as session:
        run_id = response.json()["data"]["run_id"]
        provider_calls = list(
            session.scalars(
                select(ProviderCallRecord)
                .where(ProviderCallRecord.run_id == run_id)
                .order_by(ProviderCallRecord.id.asc())
            )
        )
        assert [call.provider_id for call in provider_calls] == ["openai", "unsplash"]
        assert provider_calls[0].model_id == "gpt-5.5"


def test_image_source_query_suggestions_turn_abstract_topic_into_distinct_bilingual_angles() -> None:
    options = image_source_service._build_options(
        {
            "query": "MiniSNS 专注于社区带货",
            "locale": "zh_CN",
            "visual_context": {
                "title": "MiniSNS 专注于社区带货",
                "selected_text": "用户在社区中发现和分享商品",
            },
        }
    )
    brief = image_source_service._build_visual_brief(
        query="MiniSNS 专注于社区带货",
        options=options,
    )
    suggestions = brief["query_suggestions"]
    assert len(suggestions) == 4
    assert all(set(item) == {"display_label", "search_query"} for item in suggestions)
    assert all(image_source_service._contains_cjk(item["display_label"]) for item in suggestions)
    assert len({item["search_query"] for item in suggestions}) == 4
    assert suggestions[0]["search_query"] == "social commerce community shopping"


def test_single_source_filters_duplicates_and_small_images_and_demotes_risky_candidates() -> None:
    risky = {**_stock_candidate("pexels", 1), "description": "watermark"}
    safe = _stock_candidate("pexels", 2)
    duplicate = _stock_candidate("pexels", 3, source_url=safe["source_url"])
    items = [risky, {}, _stock_candidate("pexels", 4, width=200), safe, duplicate]
    assert image_source_service._select_candidates(items, 2) == [safe, risky]
    assert image_source_service._select_candidates(items, 1) == [safe]


def test_image_source_candidate_suggested_filename_is_safe(monkeypatch: Any) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        image_source_provider="unsplash",
        image_source_unsplash_access_key="placeholder-unsplash-key",
    )

    def fake_request_json(
        self: UnsplashImageSourceProvider,
        *,
        started: float,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        fast_first: bool = False,
    ) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": "Photo Secret Prompt 123",
                    "description": "Do not leak prompt text into filename",
                    "urls": {
                        "regular": "https://images.unsplash.com/photo-abc.webp?secret=value",
                        "thumb": "https://images.unsplash.com/photo-abc-thumb.webp",
                    },
                    "links": {"html": "https://unsplash.com/photos/photo-abc"},
                    "user": {"name": "Photo Creator"},
                }
            ]
        }

    monkeypatch.setattr(UnsplashImageSourceProvider, "_request_json", fake_request_json)

    execution = UnsplashImageSourceProvider(settings).search(
        site_id="site_alpha", query="secret commercial launch prompt",
        options=image_source_service._build_options({"provider": "unsplash", "orientation": "landscape"}),
        run_id="run_image_source_filename",
    )

    candidate = execution.result_json["images"][0]
    assert candidate["suggested_filename"].startswith("unsplash-image-")
    assert candidate["suggested_filename"].endswith(".webp")
    assert candidate["filename_basis"]["owner"] == "wordpress_write_ability_final"
    handoff = execution.result_json["ai_generation_handoff"]
    assert handoff["trigger"] == "manual_user_action"
    assert handoff["runtime"]["ability_name"] == "npcink-cloud/generate-image"
    assert handoff["runtime"]["profile_id"] == "grok-imagine-image-quality"
    assert handoff["runtime"]["execution_kind"] == "image_generation"
    assert handoff["input_defaults"]["aspect_ratio"] == "16:9"
    assert "response_format" not in handoff["input_defaults"]
    assert handoff["required_local_fields"] == ["prompt"]
    assert handoff["prompt_prefill_plan"]["mode"] == "local_context_prefill"
    assert handoff["prompt_prefill_plan"]["owner"] == "local_plugin_ui"
    assert handoff["prompt_prefill_plan"]["requires_user_review"] is True
    assert handoff["local_prompt_sources"][0] == "cloud_llm_prompt_planner.prompt_candidates"
    assert handoff["local_prompt_sources"][1] == "cloud_visual_brief.prompt_candidates"
    assert (
        execution.result_json["visual_brief"]["artifact_type"] == "paragraph_image_visual_brief.v1"
    )
    assert (
        execution.result_json["visual_brief"]["evidence_policy"]["use_site_knowledge_vectors"]
        is True
    )
    assert execution.result_json["prompt_candidates"][0]["requires_operator_review"] is True
    assert handoff["prompt_candidates"][0]["source"] == "cloud_visual_brief"
    assert handoff["prompt_prefill_plan"]["safety"]["do_not_autorun"] is True
    assert handoff["batch_generation_plan"]["mode"] == "local_reviewed_batch_plan"
    assert handoff["batch_generation_plan"]["owner"] == "local_plugin_control_plane"
    assert handoff["batch_generation_plan"]["do_not_autorun"] is True
    assert handoff["direct_wordpress_write"] is False
    assert "prompt" not in candidate["suggested_filename"]
    assert "commercial" not in candidate["suggested_filename"]
    assert "secret" not in candidate["suggested_filename"]
    assert "secret=value" not in candidate["suggested_filename"]
    assert "secret commercial launch prompt" not in json.dumps(execution.result_json)


def test_image_source_rejects_oversized_provider_response(monkeypatch: Any) -> None:
    class FakeClient:
        def __init__(self, *, timeout: float, trust_env: bool) -> None:
            assert timeout > 0 and not trust_env

        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def request(
            self,
            method: str,
            url: str,
            *,
            headers: dict[str, str],
            params: dict[str, Any],
        ) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"content-length": "2000001"},
                content=b"{}",
                request=httpx.Request(method, url),
            )

    monkeypatch.setattr("app.domain.image_sources.service.httpx.Client", FakeClient)
    provider = UnsplashImageSourceProvider(
        Settings(
            _env_file=None,
            environment="test",
            image_source_provider="unsplash",
            image_source_unsplash_access_key="placeholder-unsplash-key",
        )
    )

    with pytest.raises(ImageSourceProviderError) as error:
        provider._request_json(
            started=0.0,
            method="GET",
            url="https://api.unsplash.test/search/photos",
        )

    assert error.value.error_code == "provider.invalid_response"


def test_pixabay_provider_preserves_api_endpoint_trailing_slash(monkeypatch: Any) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        admin_session_secret=TEST_ADMIN_SESSION_SECRET,
        portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        image_source_provider="pixabay",
        image_source_pixabay_base_url="https://pixabay.com/api",
        image_source_pixabay_api_key="placeholder-pixabay-key",
    )
    captured: dict[str, Any] = {}

    def fake_request_json(
        self: PixabayImageSourceProvider,
        *,
        started: float,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        fast_first: bool = False,
    ) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = params or {}
        return {
            "hits": [
                {
                    "id": 123,
                    "tags": "wordpress, editorial",
                    "largeImageURL": "https://cdn.pixabay.com/photo.jpg",
                    "previewURL": "https://cdn.pixabay.com/photo-thumb.jpg",
                    "pageURL": "https://pixabay.com/photos/wordpress-123/",
                    "user": "Pixabay Creator",
                }
            ]
        }

    monkeypatch.setattr(PixabayImageSourceProvider, "_request_json", fake_request_json)

    execution = PixabayImageSourceProvider(settings).search(
        site_id="site_alpha", query="wordpress hero image",
        options=image_source_service._build_options({"provider": "pixabay", "orientation": "landscape"}),
        run_id="run_image_source_pixabay",
    )

    assert captured["url"] == "https://pixabay.com/api/"
    assert captured["params"]["orientation"] == "horizontal"
    assert execution.result_json["requested_provider_mode"] == "pixabay"
    assert execution.result_json["resolved_provider"] == "pixabay"
    assert execution.result_json["handoff"]["available_actions"][0]["action_id"] == (
        "ai_generate_image"
    )
    candidate = execution.result_json["images"][0]
    assert candidate["provider"] == "pixabay"
    assert candidate["thumbnail_url"] == "https://cdn.pixabay.com/photo-thumb.jpg"


def test_image_source_ai_generation_handoff_uses_orientation_defaults() -> None:
    result = image_source_service._build_result(
        provider_id="unsplash",
        query="private product prompt",
        options={
            "per_page": 1,
            "provider": "unsplash",
            "orientation": "portrait",
            "purpose": "featured_image_reference",
        },
        candidates=[],
        usage=ImageSourceProviderUsage(
            provider_id="unsplash",
            model_id="image-source-search",
            instance_id="cloud-managed",
            region="unspecified",
            latency_ms=0,
        ),
    )

    handoff = result.result_json["ai_generation_handoff"]
    assert handoff["input_defaults"]["aspect_ratio"] == "3:4"
    assert handoff["runtime"]["policy"] == {"allow_fallback": False}
    assert handoff["source_context"]["query_hash"]
    prefill_plan = handoff["prompt_prefill_plan"]
    assert prefill_plan["source_priority"][0] == "user_edited_prompt"
    assert prefill_plan["local_prompt_fields"][2]["field"] == "composition"
    assert "Portrait composition" in prefill_plan["local_prompt_fields"][2]["default"]
    assert prefill_plan["safety"]["must_review_before_execute"] is True
    assert prefill_plan["safety"]["direct_wordpress_write"] is False
    assert "private product prompt" not in json.dumps(result.result_json)


def test_image_source_ai_generation_prefill_plan_tracks_product_purpose() -> None:
    result = image_source_service._build_result(
        provider_id="unsplash",
        query="product lifestyle image",
        options={
            "per_page": 1,
            "provider": "unsplash",
            "orientation": "square",
            "purpose": "product_gallery_image",
        },
        candidates=[],
        usage=ImageSourceProviderUsage(
            provider_id="unsplash",
            model_id="image-source-search",
            instance_id="cloud-managed",
            region="unspecified",
            latency_ms=0,
        ),
    )

    handoff = result.result_json["ai_generation_handoff"]
    prefill_plan = handoff["prompt_prefill_plan"]
    assert handoff["input_defaults"]["aspect_ratio"] == "1:1"
    assert "Professional product photography" in prefill_plan["local_prompt_fields"][3]["default"]
    assert prefill_plan["assembly"]["section_order"] == [
        "subject",
        "context",
        "composition",
        "style",
        "constraints",
    ]
    assert "product lifestyle image" not in json.dumps(result.result_json)


def test_image_source_ai_generation_batch_plan_is_bounded_and_local_owned() -> None:
    result = image_source_service._build_result(
        provider_id="unsplash",
        query="article image set",
        options={
            "per_page": 25,
            "provider": "unsplash",
            "orientation": "landscape",
            "purpose": "article_media_set",
        },
        candidates=[],
        usage=ImageSourceProviderUsage(
            provider_id="unsplash",
            model_id="image-source-search",
            instance_id="cloud-managed",
            region="unspecified",
            latency_ms=0,
        ),
    )

    batch_plan = result.result_json["ai_generation_handoff"]["batch_generation_plan"]
    assert batch_plan["status"] == "available_with_local_orchestration"
    assert batch_plan["requires_entitlement"] is True
    assert batch_plan["requires_user_review"] is True
    assert batch_plan["requires_per_item_prompt_review"] is True
    assert batch_plan["max_items_per_user_action"] == 10
    assert batch_plan["recommended_execution_pattern"] == "inline"
    assert batch_plan["future_execution_pattern"] == "whole_run_offload"
    assert batch_plan["write_owner"] == "local_wordpress_approval_flow"
    assert batch_plan["direct_wordpress_write"] is False
    assert batch_plan["failure_policy"]["partial_results_allowed"] is True
