from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.adapters.repositories.commercial_repository import CommercialRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.domain.commercial.credits import (
    AI_CREDIT_BREAKDOWN_ORDER,
    AI_CREDIT_CAPABILITY_POLICY_REGISTRY,
    AI_CREDIT_CHARGE_CAPABILITY_REQUIRED_FIELDS,
    AI_CREDIT_CHARGE_COMPONENT_REQUIRED_FIELDS,
    AI_CREDIT_CHARGE_CONTRACT_VERSION,
    AI_CREDIT_COMPONENT_POLICY_REGISTRY,
    AI_CREDIT_FEATURE_CHARGE_RULE_REQUIRED_FIELDS,
    AI_CREDIT_FEATURE_CHARGE_RULES,
    AI_CREDIT_FEATURE_CHARGE_RULES_VERSION,
    AI_CREDIT_RATE_VERSION,
    build_credit_breakdown_from_ledger,
    estimate_runtime_request_ai_credits,
    ledger_rate_version,
    list_ai_credit_feature_charge_rules,
    record_credit_ledger_component,
    usage_meter_credit_component,
)
from app.domain.commercial.service import CommercialService
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.service import RuntimeService


def _sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+pysqlite:///{tmp_path / 'ai-credit-policy.sqlite3'}"


def test_ai_credit_component_registry_covers_every_breakdown_key() -> None:
    assert set(AI_CREDIT_BREAKDOWN_ORDER) == set(AI_CREDIT_COMPONENT_POLICY_REGISTRY)
    for source_type, policy in AI_CREDIT_COMPONENT_POLICY_REGISTRY.items():
        assert policy["source_type"] == source_type
        assert set(AI_CREDIT_CHARGE_COMPONENT_REQUIRED_FIELDS) <= set(policy)
        assert policy["charge_mode"] in {"consume", "meter_only"}
        assert policy["unit"]
        assert float(policy["rate"]) >= 0
        assert float(policy["minimum_charge"]) >= 0
        assert policy["budget_key"] == "ai_credits"


def test_ai_credit_capability_registry_defines_required_runtime_families() -> None:
    required_keys = {
        "runtime:text",
        "runtime:web_search",
        "runtime:image",
        "runtime:site_knowledge",
        "runtime:batch",
    }
    assert required_keys <= set(AI_CREDIT_CAPABILITY_POLICY_REGISTRY)
    for capability_key, policy in AI_CREDIT_CAPABILITY_POLICY_REGISTRY.items():
        assert policy["capability_key"] == capability_key
        assert set(AI_CREDIT_CHARGE_CAPABILITY_REQUIRED_FIELDS) <= set(policy)
        assert policy["charge_mode"]
        assert float(policy["request_base_credits"]) >= 0
        assert policy["ledger_components"]
        assert policy["budget_key"] == "ai_credits"


def test_ai_credit_feature_charge_rules_cover_billable_components() -> None:
    assert list_ai_credit_feature_charge_rules()
    referenced_components: set[str] = set()
    for feature_key, rule in AI_CREDIT_FEATURE_CHARGE_RULES.items():
        assert rule["feature_key"] == feature_key
        assert set(AI_CREDIT_FEATURE_CHARGE_RULE_REQUIRED_FIELDS) <= set(rule)
        assert rule["contract_version"] == AI_CREDIT_FEATURE_CHARGE_RULES_VERSION
        assert rule["budget_key"] == "ai_credits"
        capability_key = str(rule["capability_key"])
        assert capability_key in AI_CREDIT_CAPABILITY_POLICY_REGISTRY
        capability_components = set(
            str(component)
            for component in AI_CREDIT_CAPABILITY_POLICY_REGISTRY[capability_key][
                "ledger_components"
            ]
        )
        rule_components = {str(component) for component in rule["ledger_components"]}
        assert rule_components <= capability_components
        assert rule_components <= set(AI_CREDIT_COMPONENT_POLICY_REGISTRY)
        referenced_components.update(rule_components)

    billable_components = {
        source_type
        for source_type, policy in AI_CREDIT_COMPONENT_POLICY_REGISTRY.items()
        if policy["charge_mode"] == "consume"
    }
    assert billable_components <= referenced_components


def test_ai_credit_charge_contract_document_points_to_single_registry() -> None:
    contract = Path("docs/ai-credit-charge-contract-v1.md").read_text(encoding="utf-8")
    assert AI_CREDIT_CHARGE_CONTRACT_VERSION == "ai-credit-charge-contract-v1"
    assert "app/domain/commercial/credits.py" in contract
    assert "Do not add a second billing registry" in contract
    assert AI_CREDIT_FEATURE_CHARGE_RULES_VERSION in contract


def test_runtime_execute_authorization_calls_include_ai_credit_estimates() -> None:
    source = Path("app/domain/runtime/service.py").read_text(encoding="utf-8")
    for block in source.split("authorize_runtime_request(")[1:]:
        call = block.split(")\n", 1)[0]
        if 'request_kind="execute"' not in call and "SITE_KNOWLEDGE_STATUS_ABILITY" not in call:
            continue
        assert "estimated_ai_credits=" in call


def test_ai_credit_estimates_match_declared_provider_components() -> None:
    assert estimate_runtime_request_ai_credits(
        ability_family="workflow",
        execution_kind="text",
    ) == 1.0
    assert estimate_runtime_request_ai_credits(
        ability_family="tool",
        execution_kind="web_search",
        payload_json={"provider": "zhihu", "source_type": "zhida_deepsearch"},
    ) == 11.0
    assert usage_meter_credit_component(
        SimpleNamespace(
            meter_key="provider_calls",
            quantity=1,
            execution_kind="text",
            ability_family="workflow",
            payload_json={"managed_source": "web_search", "source_type": "web_search"},
        )
    )["source_type"] == "web_search"
    assert usage_meter_credit_component(
        SimpleNamespace(
            meter_key="provider_calls",
            quantity=1,
            execution_kind="text",
            ability_family="workflow",
            payload_json={
                "provider": "zhihu",
                "managed_source": "web_search",
                "source_type": "zhida_deepsearch",
            },
        )
    )["source_type"] == "zhihu_direct_answer_deepsearch"
    assert usage_meter_credit_component(
        SimpleNamespace(
            meter_key="provider_calls",
            quantity=1,
            execution_kind="image_generation",
            ability_family="vision",
            payload_json={"source_type": "image_prompt_translation"},
        )
    )["source_type"] == "provider_calls_other"
    assert estimate_runtime_request_ai_credits(
        ability_family="vision",
        execution_kind="image_source",
    ) == 4.0
    assert estimate_runtime_request_ai_credits(
        ability_name="npcink-cloud/site-knowledge-sync",
        ability_family="knowledge",
        execution_kind="site_knowledge",
        payload_json={"billing_mode": "consume_ai_credits"},
    ) == 0.0


def test_native_article_estimate_matches_short_metered_search(tmp_path: Path) -> None:
    service = RuntimeService(_sqlite_url(tmp_path))
    request = RuntimeRequest(
        site_id="site_alpha",
        ability_name="npcink-cloud/site-knowledge-search",
        ability_family="knowledge",
        channel="wordpress",
        execution_kind="knowledge",
        profile_id="knowledge.default",
        input_payload={"query": "图片优化", "intent": "site_search"},
    )
    assert service._estimate_runtime_request_ai_credits(request) == 1
    request.input_payload["search_surface"] = "wordpress_native_articles_v1"
    assert service._estimate_runtime_request_ai_credits(request) == 1.01
    for quantity, expected in [
        (0, 0), (1, 0.01), (10, 0.01), (11, 0.02), (1000, 1), (1001, 1.01),
    ]:
        event = SimpleNamespace(meter_key="tokens_total", quantity=quantity,
                                execution_kind="knowledge", payload_json={})
        component = usage_meter_credit_component(event)
        assert (component["ai_credits"] if component else 0) == expected


def test_specialized_runtime_does_not_preflight_automatic_search_it_cannot_run(
    tmp_path: Path,
) -> None:
    service = RuntimeService(_sqlite_url(tmp_path))
    request = RuntimeRequest(
        site_id="site_alpha",
        ability_name="npcink-cloud/site-knowledge-status",
        ability_family="knowledge",
        channel="openapi",
        execution_kind="knowledge",
        profile_id="knowledge.default",
        input_payload={
            "topic": "latest status",
            "search_policy": {"mode": "auto", "intent": "news"},
        },
    )

    assert service._estimate_runtime_request_ai_credits(request) == 0.0


def test_automatic_search_preflight_uses_explicit_provider_component(
    tmp_path: Path,
) -> None:
    service = RuntimeService(_sqlite_url(tmp_path))
    request = RuntimeRequest(
        site_id="site_alpha",
        ability_name="npcink-abilities-toolkit/build-article-block-plan",
        ability_family="workflow",
        channel="openapi",
        execution_kind="text",
        profile_id="text.ai",
        input_payload={
            "topic": "latest WordPress AI search trends",
            "search_policy": {
                "mode": "auto",
                "intent": "news",
                "provider": "zhihu",
            },
        },
    )

    assert service._estimate_runtime_request_ai_credits(request) == 3.0


def test_automatic_search_preflight_preserves_zhihu_deepsearch_component(
    tmp_path: Path,
) -> None:
    service = RuntimeService(_sqlite_url(tmp_path))
    request = RuntimeRequest(
        site_id="site_alpha",
        ability_name="npcink-abilities-toolkit/build-article-block-plan",
        ability_family="workflow",
        channel="openapi",
        execution_kind="text",
        profile_id="text.ai",
        input_payload={
            "topic": "latest WordPress AI search trends",
            "search_policy": {
                "mode": "required",
                "intent": "zhida_deepsearch",
                "provider": "zhihu",
            },
        },
    )

    assert service._estimate_runtime_request_ai_credits(request) == 11.0


def test_automatic_search_preflight_keeps_auto_provider_on_generic_rate(
    tmp_path: Path,
) -> None:
    service = RuntimeService(_sqlite_url(tmp_path))
    request = RuntimeRequest(
        site_id="site_alpha",
        ability_name="npcink-abilities-toolkit/build-article-block-plan",
        ability_family="workflow",
        channel="openapi",
        execution_kind="text",
        profile_id="text.ai",
        input_payload={
            "topic": "latest WordPress AI search trends",
            "search_policy": {
                "mode": "required",
                "intent": "zhida_deepsearch",
                "provider": "auto",
            },
        },
    )

    assert service._estimate_runtime_request_ai_credits(request) == 6.0


def test_site_knowledge_credit_estimates() -> None:
    assert estimate_runtime_request_ai_credits(
        ability_name="npcink-cloud/site-knowledge-search",
        ability_family="knowledge",
        execution_kind="site_knowledge",
        payload_json={"billing_mode": "meter_only"},
    ) == 1.0
    assert estimate_runtime_request_ai_credits(
        ability_name="npcink-cloud/site-knowledge-status",
        ability_family="knowledge",
        execution_kind="knowledge",
    ) == 0.0


def test_site_knowledge_status_usage_is_evidence_only() -> None:
    status_event = SimpleNamespace(
        meter_key="runs",
        quantity=1,
        payload_json={"ability_name": "npcink-cloud/site-knowledge-status"},
    )
    search_event = SimpleNamespace(
        meter_key="runs",
        quantity=1,
        payload_json={"ability_name": "npcink-cloud/site-knowledge-search"},
    )

    assert usage_meter_credit_component(status_event) is None
    assert usage_meter_credit_component(search_event) == {
        **AI_CREDIT_COMPONENT_POLICY_REGISTRY["runs"],
        "quantity": 1.0,
        "ai_credits": 1.0,
    }


def test_cache_usage_meters_do_not_discount_token_credit_component() -> None:
    token_component = usage_meter_credit_component(
        SimpleNamespace(
            meter_key="tokens_total",
            quantity=4233,
            payload_json={"cost_estimate_mode": "cache_rates"},
        )
    )
    cache_components = [
        usage_meter_credit_component(
            SimpleNamespace(
                meter_key=meter_key,
                quantity=quantity,
                payload_json={"cost_estimate_mode": "cache_rates"},
            )
        )
        for meter_key, quantity in (
            ("input_tokens_uncached", 393),
            ("cache_read_tokens", 3840),
            ("cache_write_tokens", 0),
            ("cost", 0.002),
        )
    ]

    assert token_component is not None
    assert token_component["source_type"] == "tokens_total"
    assert token_component["quantity"] == 4233
    assert token_component["ai_credits"] == 4.24
    assert cache_components == [None, None, None, None]


def test_record_credit_ledger_component_is_idempotent(tmp_path: Path) -> None:
    database_url = _sqlite_url(tmp_path)
    init_schema(database_url)
    component = {
        **AI_CREDIT_COMPONENT_POLICY_REGISTRY["tokens_total"],
        "quantity": 7.0,
        "ai_credits": 0.01,
    }
    with get_session(database_url) as session:
        repository = CommercialRepository(session)
        first = record_credit_ledger_component(
            repository=repository,
            account_id="acct_credit_policy",
            site_id="site_credit_policy",
            subscription_id="sub_credit_policy",
            plan_version_id="plan_credit_policy_v1",
            run_id="run-credit-policy-1",
            provider_call_id=None,
            component=component,
            source_id="run-credit-policy-1",
            idempotency_key="credit-policy-ledger-001",
            metadata_json={"source": "test"},
        )
        second = record_credit_ledger_component(
            repository=repository,
            account_id="acct_credit_policy",
            site_id="site_credit_policy",
            subscription_id="sub_credit_policy",
            plan_version_id="plan_credit_policy_v1",
            run_id="run-credit-policy-1",
            provider_call_id=None,
            component=component,
            source_id="run-credit-policy-1",
            idempotency_key="credit-policy-ledger-001",
            metadata_json={"source": "test"},
        )
        session.commit()

    assert first is not None
    assert second is not None
    assert first.ledger_entry_id == second.ledger_entry_id
    assert first.ai_credit_delta == -0.01
    assert first.rate == 0.01 and first.rate_unit == "10_tokens_rounded_up"
    assert first.rate_version == AI_CREDIT_RATE_VERSION
    dispose_engine(database_url)


def test_site_knowledge_index_volume_is_meter_only() -> None:
    documents = AI_CREDIT_COMPONENT_POLICY_REGISTRY["vector_documents"]
    chunks = AI_CREDIT_COMPONENT_POLICY_REGISTRY["vector_chunks"]

    assert documents["charge_mode"] == "meter_only"
    assert documents["rate"] == 0.0
    assert chunks["charge_mode"] == "meter_only"
    assert chunks["rate"] == 0.0


def test_admin_credit_estimate_excludes_site_knowledge_index_maintenance(
    tmp_path: Path,
) -> None:
    service = CommercialService(_sqlite_url(tmp_path))
    maintenance = {"metering_class": "site_knowledge_index_maintenance"}
    meter_events = [
        SimpleNamespace(meter_key="runs", quantity=1, payload_json=maintenance),
        SimpleNamespace(meter_key="tokens_total", quantity=2000, payload_json=maintenance),
        SimpleNamespace(
            meter_key="provider_calls",
            quantity=1,
            execution_kind="site_knowledge",
            ability_family="knowledge",
            payload_json=maintenance,
        ),
        SimpleNamespace(meter_key="runs", quantity=1, payload_json={}),
        SimpleNamespace(meter_key="tokens_total", quantity=500, payload_json={}),
    ]

    breakdown = service._build_admin_account_credit_breakdown(
        meter_events=meter_events,
        totals={"runs": 2.0, "tokens_total": 2500.0},
        indexed_document_count=10,
        indexed_chunk_count=101,
    )
    by_key = {str(item["key"]): item for item in breakdown}

    assert by_key["runs"]["ai_credits"] == 1.0
    assert by_key["tokens_total"]["quantity"] == 500.0
    assert by_key["tokens_total"]["ai_credits"] == 0.5
    assert by_key["vector_documents"]["ai_credits"] == 0.0
    assert by_key["vector_chunks"]["ai_credits"] == 0.0
    assert "provider_calls_other" not in by_key


def test_mixed_credit_versions_keep_debits_without_repricing() -> None:
    old = SimpleNamespace(event_type="consume", source_type="tokens_total", quantity=1,
                          rate_version="ai-credit-ledger-v2", rate=1, ai_credit_delta=-1,
                          rate_unit="1000_tokens_rounded_up")
    new = SimpleNamespace(event_type="consume", source_type="tokens_total", quantity=1,
                          rate_version=AI_CREDIT_RATE_VERSION, rate=0.01, ai_credit_delta=-0.01,
                          rate_unit="10_tokens_rounded_up")
    for entries in ([old, new], [new, old]):
        assert ledger_rate_version(entries) == "mixed"
        item, = build_credit_breakdown_from_ledger(entries)
        assert item["rate_unit"] == "1000_tokens_mixed_rounding"
        assert item["ai_credits"] == 1.01
