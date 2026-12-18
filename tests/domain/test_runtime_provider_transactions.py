from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionRequest, ProviderExecutionResult
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import get_engine, get_session, worker_database_connection_retries
from app.core.models import (
    CatalogModel,
    CreditLedgerEntry,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RoutingBinding,
    RunRecord,
    ServiceSetting,
    UsageMeterEvent,
)
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.hosted_model_defaults import (
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
)
from app.domain.routing.errors import RoutingNoCandidatesError
from app.domain.runtime.errors import (
    RuntimeConcurrencyExceededError,
    RuntimeExecutionContractError,
    RuntimeIdempotencyConflictError,
    RuntimeQuotaExceededError,
)
from app.domain.runtime.provider_budget import (
    IMAGE_PROMPT_ROUTE,
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from tests.conftest import (
    bind_fixture_provider_route,
    seed_provider_model_allowlist,
    seed_site_auth,
    seed_verified_text_model_evidence,
)
from tests.domain.test_provider_budget import _budget_run, _counter_state
from tests.domain.test_runtime_provider_execution_characterization import (
    SITE_ID,
    RecordingProviderAdapter,
    runtime_harness,
    runtime_request,
)


@pytest.fixture(autouse=True, params=[False, True], ids=["default-session", "worker-session"])
def database_acquisition_scope(request: pytest.FixtureRequest) -> Iterator[None]:
    scope = worker_database_connection_retries("runtime_queue") if request.param else nullcontext()
    with scope:
        yield


class InspectingProvider(RecordingProviderAdapter):
    before_execute: Callable[[ProviderExecutionRequest], None]

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.before_execute(request)
        return super().execute(request)


def provider(*, outcomes: list[dict[str, object]] | None = None) -> InspectingProvider:
    return InspectingProvider(
        provider_id="provider_primary",
        model_id="model_primary",
        instance_id="instance_primary_balanced",
        tier="balanced",
        outcomes=outcomes
        or [
            {
                "output": {"output_text": "bounded suggestion"},
                "tokens_in": 100,
                "tokens_out": 50,
                "cost": 0.0001,
            }
        ],
    )


@pytest.mark.parametrize("override", [
    {"enabled": True}, {"mode": "inline"}, {"callback_mode": "terminal_callback_required"},
])
def test_backend_overrides_cannot_rewrite_the_contract_before_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: dict[str, object],
) -> None:
    adapter = provider()
    adapter.before_execute = lambda request: pytest.fail("dispatch before contract validation")
    with runtime_harness(tmp_path, [adapter]) as harness:
        service = harness.service
        request = runtime_request(idempotency_key="bounds", allow_fallback=False, retry_max=0)
        request.task_backend = {
            "enabled": "enabled" not in override,
            "mode": "queue", "callback_mode": "polling_preferred",
        }
        monkeypatch.setattr(service.commercial_service, "authorize_runtime_request", lambda **kw: {
            "runtime_policy_overrides": {"task_backend": override},
        })
        for operation in (service.resolve, service.execute):
            with pytest.raises(RuntimeExecutionContractError) as error:
                operation(request)
            assert error.value.error_code == "runtime.contract_override_out_of_range"
        with get_session(harness.database_url) as session:
            assert session.scalar(select(RunRecord)) is None
            assert session.scalar(select(ProviderCallRecord)) is None


def test_restricted_backend_keeps_original_contract_for_evidence(tmp_path: Path) -> None:
    with runtime_harness(tmp_path, [provider()]) as harness:
        service = harness.service
        backend = {"enabled": True, "mode": "queue", "polling_interval_sec": 5}
        original = service.contract_validator.apply_execution_contract(
            {}, execution_contract={"task_backend": backend},
        )
        effective = service._apply_commercial_policy_overrides(original, commercial_decision={
            "runtime_policy_overrides": {"task_backend": {"enabled": False}},
        })
        assert effective["task_backend"] == {**backend, "enabled": False}
        assert original["task_backend"]["enabled"] is True
        assert effective["execution_contract"]["task_backend"]["enabled"] is True


def test_dispatch_returns_connection_with_durable_admission_and_spend_claims(
    tmp_path: Path,
) -> None:
    adapter = provider()
    observed: list[str] = []
    with runtime_harness(tmp_path, [adapter]) as harness:

        def inspect(request: ProviderExecutionRequest) -> None:
            assert get_engine(harness.database_url).pool.checkedout() == 0
            # A separate reader must see the checkpoint while the Provider is waiting.
            with get_session(harness.database_url) as session:
                run = session.get(RunRecord, request.run_id)
                assert run is not None and run.status == "running"
                meters = list(session.scalars(select(UsageMeterEvent)))
                assert [(m.meter_key, m.quantity) for m in meters] == [("runs", 1)]
                claims = list(session.scalars(select(ProviderBudgetClaim)))
                counters = list(session.scalars(select(ProviderBudgetCounter)))
                assert len(claims) == len(counters) == 2
                assert all(c.status == "claimed" for c in claims)
                assert all(c.reserved_cost > 0 for c in counters)
                assert session.scalar(select(ProviderCallRecord)) is None
            observed.append(request.run_id)

        adapter.before_execute = inspect
        response = harness.service.execute(
            runtime_request(
                idempotency_key="checkpoint",
                allow_fallback=False,
                retry_max=0,
            )
        )
        assert response.status == "succeeded" and observed == [response.run_id]
        with get_session(harness.database_url) as session:
            assert len(list(session.scalars(select(ProviderCallRecord)))) == 1
            assert Counter(session.scalars(select(UsageMeterEvent.meter_key))) == {
                "runs": 1, "provider_calls": 1, "tokens_in": 1, "tokens_out": 1, "tokens_total": 1,
                "cost_cny": 1, "input_tokens_uncached": 1,
            }
            assert sum(c.ai_credit_delta for c in session.scalars(select(CreditLedgerEntry))) == -2
            assert all(
                c.status == "reconciled" for c in session.scalars(select(ProviderBudgetClaim))
            )
            assert all(
                c.reserved_cost == pytest.approx(0.0006)
                for c in session.scalars(select(ProviderBudgetCounter))
            )


def test_inflight_replay_reuses_durable_run_without_another_provider_call(tmp_path: Path) -> None:
    adapter = provider()
    with runtime_harness(tmp_path, [adapter]) as harness:
        request = runtime_request(idempotency_key="inflight", allow_fallback=False, retry_max=0)

        def replay(provider_request: ProviderExecutionRequest) -> None:
            assert get_engine(harness.database_url).pool.checkedout() == 0
            response = harness.service.execute(request)
            assert response.run_id == provider_request.run_id
            assert response.status == "running" and response.idempotent_replay is True

        adapter.before_execute = replay
        response = harness.service.execute(request)
        assert response.status == "succeeded" and len(adapter.attempts) == 1
        replayed = harness.service.execute(request)
        assert replayed.run_id == response.run_id and replayed.idempotent_replay is True
        with get_session(harness.database_url) as session:
            assert len(list(session.scalars(select(RunRecord)))) == 1
            assert Counter(session.scalars(select(UsageMeterEvent.meter_key))) == {
                "runs": 1, "provider_calls": 1, "tokens_in": 1, "tokens_out": 1, "tokens_total": 1,
                "cost_cny": 1, "input_tokens_uncached": 1,
            }
            assert sum(c.ai_credit_delta for c in session.scalars(select(CreditLedgerEntry))) == -2


@pytest.mark.parametrize("limit", ["concurrency", "credits"])
def test_durable_admission_still_enforces_limits_during_provider_wait(
    tmp_path: Path,
    limit: str,
) -> None:
    adapter = provider()
    with runtime_harness(tmp_path, [adapter]) as harness:
        seed_site_auth(
            harness.database_url,
            site_id=SITE_ID,
            concurrency={"max_active_runs": 1 if limit == "concurrency" else 8},
            budgets={"max_ai_credits_per_period": 1 if limit == "credits" else 1000},
        )

        def reject_another_request(_request: ProviderExecutionRequest) -> None:
            expected = (
                RuntimeConcurrencyExceededError
                if limit == "concurrency"
                else RuntimeQuotaExceededError
            )
            with pytest.raises(expected):
                harness.service.execute(
                    runtime_request(
                        idempotency_key="another",
                        allow_fallback=False,
                        retry_max=0,
                    )
                )

        adapter.before_execute = reject_another_request
        response = harness.service.execute(
            runtime_request(
                idempotency_key="admitted",
                allow_fallback=False,
                retry_max=0,
            )
        )
        assert response.status == "succeeded" and len(adapter.attempts) == 1


def test_retry_checkpoints_previous_call_evidence_before_next_provider_wait(tmp_path: Path) -> None:
    adapter = provider(
        outcomes=[
            {"error_code": "provider.rate_limited", "tokens_in": 7, "cost": 0.00001},
            {
                "output": {"output_text": "recovered"},
                "tokens_in": 100,
                "tokens_out": 50,
                "cost": 0.0001,
            },
        ]
    )
    with runtime_harness(tmp_path, [adapter]) as harness:

        def inspect(_request: ProviderExecutionRequest) -> None:
            assert get_engine(harness.database_url).pool.checkedout() == 0
            with get_session(harness.database_url) as session:
                calls = list(session.scalars(select(ProviderCallRecord)))
                assert len(calls) == len(adapter.attempts)
                if calls:
                    assert calls[0].error_code == "provider.rate_limited"

        adapter.before_execute = inspect
        response = harness.service.execute(
            runtime_request(
                idempotency_key="retry",
                allow_fallback=False,
                retry_max=1,
            )
        )
        assert response.status == "succeeded" and len(adapter.attempts) == 2
        with get_session(harness.database_url) as session:
            assert len(list(session.scalars(select(ProviderCallRecord)))) == 2
            meters = list(session.scalars(select(UsageMeterEvent)))
            # The zero output-token meter on the failed attempt remains omitted.
            assert Counter(m.meter_key for m in meters) == {
                "runs": 1, "provider_calls": 2, "tokens_in": 2, "tokens_out": 1, "tokens_total": 2,
                "cost_cny": 2, "input_tokens_uncached": 2,
            }
            assert sum(m.quantity for m in meters if m.meter_key == "tokens_total") == 157
            assert sum(m.quantity for m in meters if m.meter_key == "provider_calls") == 2


def test_unknown_dispatch_failure_preserves_evidence_and_never_automatically_replays(
    tmp_path: Path,
) -> None:
    adapter = provider()
    with runtime_harness(tmp_path, [adapter]) as harness:
        request = runtime_request(idempotency_key="unknown", allow_fallback=False, retry_max=0)

        def crash(_request: ProviderExecutionRequest) -> None:
            raise RuntimeError("simulated process failure after dispatch checkpoint")

        adapter.before_execute = crash
        with pytest.raises(RuntimeError, match="simulated process failure"):
            harness.service.execute(request)
        replay = harness.service.execute(request)
        assert replay.status == "running" and replay.idempotent_replay is True
        with get_session(harness.database_url) as session:
            run = session.get(RunRecord, replay.run_id)
            assert run is not None and run.finished_at is None
            assert run.callback_status == "not_requested"
            assert session.scalar(select(ProviderCallRecord)) is None
            assert len(list(session.scalars(select(UsageMeterEvent)))) == 1
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2 and all(c.status == "claimed" for c in claims)


@pytest.mark.parametrize(
    "changes",
    [
        {"storage_mode": "no_store"},
        {"retention_ttl": 120},
        {"timeout_seconds": 12},
        {"retry_max": 1},
        {"task_backend": {"enabled": True}},
        {"canonical_run_id": "changed"},
    ],
)
def test_idempotency_rejects_changed_client_execution_contract(
    tmp_path: Path, changes: dict
) -> None:
    adapter = provider()
    adapter.before_execute = lambda request: None
    with runtime_harness(tmp_path, [adapter]) as harness:
        request = runtime_request(
            idempotency_key="contract-identity", allow_fallback=False, retry_max=0
        )
        harness.service.execute(request)
        with pytest.raises(RuntimeIdempotencyConflictError):
            harness.service.execute(replace(request, **changes))
        assert len(adapter.attempts) == 1


def test_idempotency_replays_before_resolving_current_routes(tmp_path: Path, monkeypatch) -> None:
    adapter = provider()
    adapter.before_execute = lambda request: None
    with runtime_harness(tmp_path, [adapter]) as harness:
        request = runtime_request(
            idempotency_key="route-independent", allow_fallback=False, retry_max=0
        )
        first = harness.service.execute(request)

        def unavailable(**kwargs):
            raise AssertionError("replay must not resolve current health/prices/routes")

        monkeypatch.setattr(harness.service.routing_service, "resolve", unavailable)
        replay = harness.service.execute(request)
        assert replay.run_id == first.run_id and replay.idempotent_replay
        assert len(adapter.attempts) == 1
        with get_session(harness.database_url) as session:
            assert sum(c.ai_credit_delta for c in session.scalars(select(CreditLedgerEntry))) == -2


def test_legacy_identity_can_replay_and_upgrade_without_current_candidates(
    tmp_path: Path, monkeypatch
) -> None:
    adapter = provider()
    adapter.before_execute = lambda request: None
    with runtime_harness(tmp_path, [adapter]) as harness:
        request = runtime_request(idempotency_key="legacy", allow_fallback=False, retry_max=0)
        service = harness.service
        resolution = service.routing_service.resolve(
            profile_id=request.profile_id, execution_kind=request.execution_kind
        )
        old_policy = service._apply_routing_snapshot(
            service._merge_policy(resolution.default_policy, request.policy),
            resolution,
        )
        old_policy.pop("frozen_text_routes", None)
        old_hash = service.run_lifecycle_service.build_request_fingerprint(request, old_policy)
        first = service.execute(request)
        with get_session(harness.database_url) as session:
            run = session.get(RunRecord, first.run_id)
            policy = dict(run.policy_json)
            policy.pop("request_identity_version", None)
            run.policy_json = policy
            run.request_fingerprint = old_hash
            session.commit()
        monkeypatch.setattr(
            service.routing_service, "resolve", lambda **kw: pytest.fail("resolved legacy route")
        )
        # Legacy hashes excluded controls. A conflict must not upgrade the saved identity.
        with pytest.raises(RuntimeIdempotencyConflictError):
            service.execute(replace(request, timeout_seconds=12))
        with get_session(harness.database_url) as session:
            run = session.get(RunRecord, first.run_id)
            assert "request_identity_version" not in run.policy_json
            assert run.request_fingerprint == old_hash
        replay = service.execute(request)
        assert replay.run_id == first.run_id and replay.idempotent_replay
        with get_session(harness.database_url) as session:
            run = session.get(RunRecord, first.run_id)
            assert run.policy_json["request_identity_version"] == 2
        assert len(adapter.attempts) == 1


@pytest.mark.parametrize("snapshot", ["legacy", "missing", "no_valid_identity"])
def test_worker_rejects_unbound_or_incomplete_text_snapshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snapshot: str,
) -> None:
    adapter = provider()
    requests: list[ProviderExecutionRequest] = []
    adapter.before_execute = requests.append
    with runtime_harness(tmp_path, [adapter]) as harness:
        service = harness.service
        request = runtime_request(idempotency_key="old-queue", allow_fallback=False, retry_max=0)
        request.execution_pattern = "whole_run_offload"
        request.task_backend = {"enabled": True, "mode": "polling"}
        queued = service.execute(request)
        assert queued.status == "queued" and not requests
        with get_session(harness.database_url) as session:
            run = session.get(RunRecord, queued.run_id)
            assert run is not None
            policy = dict(run.policy_json)
            policy.pop("routing_candidates")
            if snapshot == "legacy":
                policy["routing_candidates"] = [None, {}, {
                    "provider_id": adapter.provider_id, "model_id": "saved-model",
                    "instance_id": "saved-instance", "endpoint_variant": "chat_completions",
                    "price_input": "0.125", "price_output": "0.25",
                }]
            elif snapshot == "no_valid_identity":
                policy["routing_candidates"] = [None, {"model_id": "incomplete"}]
            run.policy_json = policy
            session.commit()

        monkeypatch.setattr(
            service.routing_service, "resolve", lambda **kw: pytest.fail("re-routed saved slot"),
        )
        processed = service.process_next_queued_run(timeout_seconds=0)
        assert processed and processed["status"] == "failed" and not requests
        with get_session(harness.database_url) as session:
            failed = session.get_one(RunRecord, queued.run_id)
            assert failed.error_code == "routing.text_route_changed"
            assert session.scalar(select(ProviderCallRecord)) is None
            assert session.scalar(select(ProviderBudgetClaim)) is None


@pytest.mark.parametrize(("budget_after_claim", "prior"), [
    ("strict", "claimed"), ("strict", "unknown"), ("loose", "settled"),
    ("loose-unconfigured", "settled"), ("disabled", "settled"),
])
def test_saved_budget_receipt_does_not_retry_or_fall_back(
    tmp_path: Path, budget_after_claim: str, prior: str,
) -> None:
    primary = provider()
    backup = RecordingProviderAdapter(
        provider_id="provider_spare", model_id="model_spare", instance_id="instance_spare",
        tier="balanced", outcomes=[{"output": {"output_text": "must not dispatch"}}],
    )
    primary.before_execute = lambda _: pytest.fail("replayed provider dispatch")
    with runtime_harness(tmp_path, [primary, backup]) as harness:
        request = runtime_request(
            idempotency_key="existing-permit", allow_fallback=True, retry_max=2
        )
        request.execution_pattern = "whole_run_offload"
        request.task_backend = {"enabled": True, "mode": "polling"}
        queued = harness.service.execute(request)
        assert queued.status == "queued"
        budget = ProviderBudgetService()
        with get_session(harness.database_url) as session:
            run = session.get_one(RunRecord, queued.run_id)
            policy = dict(run.policy_json)
            assert policy["allow_fallback"] is True and policy["max_retries"] == 2
            assert [r["instance_id"] for r in policy["routing_candidates"]] == [
                primary.instance_id, backup.instance_id,
            ]
            _, seed_request = _budget_run(run.run_id)
            seed_request = replace(
                seed_request, site_id=run.site_id, model_id=primary.model_id,
                execution_kind="text", instance_id=primary.instance_id,
                endpoint_variant=primary.endpoint_variant,
            )
            receipt = budget.claim_native_text(
                session=session, run=run, request=seed_request, provider_id=primary.provider_id,
            )
            assert not receipt.replayed
            if prior != "claimed":
                outcome = ProviderExecutionResult(
                    output={}, latency_ms=1, tokens_in=0, tokens_out=0, cost=0,
                    reported_usage=NormalizedProviderUsage(10, 0, 10, 0, 0)
                    if prior == "settled" else None,
                )
                harness.service.provider_execution_service.record_native_text_call(
                    repository=RuntimeRepository(session), run=run, budget=budget,
                    candidate=harness.service._deserialize_routing_candidates(policy)[0],
                    receipt=receipt, outcome=outcome, retry_count=0,
                )
            setting = session.get_one(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
            if budget_after_claim.startswith("loose"):
                setting.config_json = {
                    **setting.config_json,
                    "require_provider_configuration": False,
                }
                if budget_after_claim == "loose-unconfigured":
                    setting.config_json = {**setting.config_json, "providers": {}}
            setting.enabled = budget_after_claim != "disabled"
            session.commit()
            before = _counter_state(session)
            before_claims = {row.claim_id: (row.status, row.actual_cost) for row in
                             session.scalars(select(ProviderBudgetClaim))}
        result = harness.service.process_next_queued_run(timeout_seconds=0)
        assert result and result["status"] == "failed"
        assert not backup.attempts
        with get_session(harness.database_url) as session:
            run = session.get_one(RunRecord, queued.run_id)
            assert run.error_code == (
                "runtime.execute_failed" if budget_after_claim in {"disabled", "loose-unconfigured"}
                else "provider.budget_dispatch_replayed"
            )
            assert not run.fallback_used
            assert len(list(session.scalars(select(ProviderCallRecord)))) == int(prior != "claimed")
            assert _counter_state(session) == before
            assert {row.claim_id: (row.status, row.actual_cost) for row in
                    session.scalars(select(ProviderBudgetClaim))} == before_claims


@pytest.mark.parametrize("image_stage", ["translation", "planner"])
@pytest.mark.parametrize("case", ["stale-chat", "stale-ollama", "stale-host", None, {
    "unit": CNY_TEXT_PRICE_UNIT, "source": "fixture", "revision": "fixture",
    "price_input": 0, "price_output": 0,
}], ids=["stale-chat", "stale-ollama", "stale-host", "damaged", "explicit-zero"])
def test_image_prompt_unsafe_candidate_is_unavailable_without_dispatch(
    tmp_path: Path, image_stage: str, case: str | dict[str, object] | None,
) -> None:
    primary = provider()
    primary.endpoint_variant = "responses"
    primary.before_execute = lambda _: pytest.fail("unsafe candidate dispatched")
    backup = RecordingProviderAdapter(
        provider_id="provider_backup", model_id="model_backup", instance_id="backup-balanced",
        tier="balanced", outcomes=[{"output": {"output_text": "unexpected USD fallback"}}],
    )
    with runtime_harness(tmp_path, [primary, backup]) as harness:
        service = harness.service
        request = runtime_request(
            idempotency_key="image-cny-prompt", allow_fallback=True, retry_max=2
        )
        request.execution_pattern = "whole_run_offload"
        request.task_backend = {"enabled": True, "mode": "polling"}
        queued = service.execute(request)
        assert queued.status == "queued"
        if isinstance(case, str):
            seed_provider_model_allowlist(
                harness.database_url, provider_id=primary.provider_id,
                kind="openai_compatible", model_ids=[primary.model_id],
            )
            with get_session(harness.database_url) as session:
                connection = session.get_one(ProviderConnection, primary.provider_id)
                connection.config_json = {
                    **connection.config_json, "model_namespace_prefix": "",
                    "model_metadata_overrides": {primary.model_id: {
                        "source": "fixture", "revision": "1",
                        "endpoint_variant": "responses",
                    }},
                }
                session.commit()
            bind_fixture_provider_route(
                harness.database_url, primary, connection_id=primary.provider_id,
            )
        with get_session(harness.database_url) as session:
            shared = session.get_one(RoutingBinding, WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID)
            shared.candidate_instance_ids = [primary.instance_id]
            if isinstance(case, str):
                connection = session.get_one(ProviderConnection, primary.provider_id)
                if case == "stale-host":
                    connection.base_url = "https://replacement.test"
                else:
                    valid_config = connection.config_json
                    endpoint = "chat_completions" if case == "stale-chat" else "ollama_chat"
                    connection.config_json = {
                        **connection.config_json, "model_metadata_overrides": {primary.model_id: {
                            "source": "fixture", "revision": "1", "endpoint_variant": endpoint,
                        }},
                    }
            else:
                model = session.get_one(CatalogModel, primary.model_id)
                model.raw_json = {**(model.raw_json or {}), TEXT_PRICE_CNY: case}
            run = session.get_one(RunRecord, queued.run_id)
            run.ability_name = "npcink-cloud/generate-image"
            run.execution_kind = "image_generation"
            session.commit()  # Resolution reads the edited fixture through a separate session.
            snapshot = service._image_prompt_snapshot()
            run.policy_json = {**run.policy_json, IMAGE_PROMPT_ROUTE: snapshot}
            session.commit()
            repository = RuntimeRepository(session)
            if image_stage == "translation":
                source = {
                    "prompt": "办公室插图",
                    "review": {
                        "prompt_translation_mode": "required",
                        "source_prompt_reviewed_by_operator": True,
                    },
                }
                assert service._translate_reviewed_image_prompt(
                    run, repository=repository, input_payload=source,
                ) == source
                assert run.status == "failed"
                assert run.error_code == "image_generation.prompt_translation_unavailable"
            else:
                assert service._build_image_source_llm_prompt_plan(
                    run, repository=repository, input_payload={"query": "editorial room"},
                    site_knowledge_context={},
                ) == {
                    "status": "unavailable", "error_code": "routing.no_candidates",
                    "fallback": "rule_prompt_candidates", "prompt_candidates": [],
                }
            session.commit()
            assert not primary.attempts and not backup.attempts
            assert not list(session.scalars(select(ProviderCallRecord)))
            assert not list(session.scalars(select(ProviderBudgetClaim)))
            assert not _counter_state(session)
            assert not list(session.scalars(select(UsageMeterEvent).where(
                UsageMeterEvent.meter_key.in_(("cost", "cost_cny")),
            )))
        if isinstance(case, str):
            if case != "stale-host":
                # Re-verification must use the restored Responses route, not the rejected override.
                with get_session(harness.database_url) as session:
                    connection = session.get_one(ProviderConnection, primary.provider_id)
                    connection.config_json = valid_config
                    session.commit()
            bind_fixture_provider_route(
                harness.database_url, primary, connection_id=primary.provider_id,
            )
            seed_verified_text_model_evidence(harness.database_url)
            with get_session(harness.database_url) as session:
                run = session.get_one(RunRecord, queued.run_id)
                snapshot = service._image_prompt_snapshot()
                quote = session.get_one(CatalogModel, primary.model_id).raw_json[TEXT_PRICE_CNY]
                snapshot["routing_candidates"][0][TEXT_PRICE_CNY] = {
                    **quote,
                    "route_fingerprint": snapshot["frozen_text_routes"][primary.instance_id],
                }
                run.policy_json = {
                    **run.policy_json,
                    IMAGE_PROMPT_ROUTE: snapshot,
                }
                candidate, chosen, _, _ = service._resolve_image_prompt_planner_candidate(
                    run, RuntimeRepository(session)
                )
                assert chosen is primary and candidate.endpoint_variant == "responses"
                assert run.policy_json[IMAGE_PROMPT_ROUTE]["frozen_text_routes"][
                    candidate.instance_id
                ]


@pytest.mark.parametrize("image_stage", ["translation", "planner"])
def test_replayed_image_prompt_stage_never_records_a_provider_call(
    tmp_path: Path, image_stage: str,
) -> None:
    adapter = provider()
    adapter.before_execute = lambda _: pytest.fail("replayed image prompt dispatch")
    with runtime_harness(tmp_path, [adapter]) as harness:
        service = harness.service
        request = runtime_request(idempotency_key="image-replayed-permit", allow_fallback=True,
                                  retry_max=2)
        request.execution_pattern = "whole_run_offload"
        request.task_backend = {"enabled": True, "mode": "polling"}
        queued = service.execute(request)
        assert queued.status == "queued"
        budget = ProviderBudgetService()
        with get_session(harness.database_url) as session:
            run = session.get_one(RunRecord, queued.run_id)
            run.ability_name = "npcink-cloud/generate-image"
            snapshot = service._image_prompt_snapshot()
            run.policy_json = {**run.policy_json, IMAGE_PROMPT_ROUTE: snapshot}
            candidate, chosen, _, _ = service._resolve_image_prompt_planner_candidate(
                run, RuntimeRepository(session)
            )
            assert chosen is adapter

            for old in ("text.balanced", "text.free-gpt55"):
                run.policy_json = {**run.policy_json, IMAGE_PROMPT_ROUTE: {
                    **snapshot, "profile_id": old,
                }}
                with pytest.raises(RoutingNoCandidatesError):
                    service._resolve_image_prompt_planner_candidate(run, RuntimeRepository(session))
            run.policy_json = {**run.policy_json, IMAGE_PROMPT_ROUTE: snapshot}
            _, seed_request = _budget_run(run.run_id)
            run.execution_kind = "image_generation"
            seed_request = replace(
                seed_request, site_id=run.site_id, model_id=candidate.model_id,
                instance_id=candidate.instance_id, endpoint_variant=candidate.endpoint_variant,
                execution_kind="text",
            )
            receipt = budget.claim_native_text(
                session=session, run=run, request=seed_request, provider_id=candidate.provider_id,
            )
            assert receipt and not receipt.replayed
            session.commit()
            repository = RuntimeRepository(session)
            if image_stage == "translation":
                source = {
                    "prompt": "办公室插图",
                    "review": {
                        "prompt_translation_mode": "required",
                        "source_prompt_reviewed_by_operator": True,
                    },
                }
                assert service._translate_reviewed_image_prompt(
                    run, repository=repository, input_payload=source,
                ) == source
                assert run.status == "failed" and run.error_code == (
                    "image_generation.prompt_translation_failed"
                )
            else:
                result = service._build_image_source_llm_prompt_plan(
                    run, repository=repository, input_payload={"query": "editorial room"},
                    site_knowledge_context={},
                )
                assert result["status"] == "failed"
                assert result["error_code"] == "provider.budget_dispatch_replayed"
                assert result["fallback"] == "rule_prompt_candidates"
            session.commit()
            assert not list(session.scalars(select(ProviderCallRecord)))
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert {row.claim_id for row in claims} == set(receipt.claim_ids)
            assert all(row.status == "claimed" and row.actual_cost is None for row in claims)
