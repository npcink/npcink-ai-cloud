from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import FrozenInstanceError, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE,
    VISION_PROVIDER_ERROR_MESSAGE,
    ProviderCatalogSnapshot,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
    ProviderMediaCandidate,
)
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import ProviderBudgetClaim, ProviderCallRecord, RunRecord, ServiceSetting, Site
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    NativeTextBudgetSettlement,
    ProviderBudgetService,
)
from app.domain.runtime.provider_execution import (
    ProviderCallEvidenceCommand,
    ProviderOutputDecision,
    ProviderOutputFinalizationError,
    RuntimeProviderExecutionService,
)


class RecordingUsageRecorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.amounts: list[float | None] = []

    def record_provider_call_usage(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_call: ProviderCallRecord,
        usage_context: dict[str, object] | None = None,
        native_settlement: NativeTextBudgetSettlement | None = None,
    ) -> None:
        if native_settlement is not None:
            self.amounts.append(native_settlement.consume(session, provider_call).amount_cny)
        self.calls.append(
            {
                "session": session,
                "run": run,
                "provider_call": provider_call,
                "usage_context": usage_context,
            }
        )


@dataclass(frozen=True, slots=True)
class Candidate:
    provider_id: str
    model_id: str
    instance_id: str
    endpoint_variant: str = "responses"
    region: str = "test-region"
    context_window: int | None = None
    price_input: float | None = None
    price_output: float | None = None
    price_cache_read: float | None = None
    price_cache_write: float | None = None


class SequenceProvider:
    allow_sample_execution = True
    _http_enabled = False
    display_name = "Sequence Provider"
    adapter_type = "test"

    def __init__(self, provider_id: str, outcomes: list[object]) -> None:
        self.provider_id = provider_id
        self.outcomes = outcomes
        self.attempts: list[int] = []

    def fetch_catalog(self) -> ProviderCatalogSnapshot:
        raise AssertionError("catalog is not used by provider execution tests")

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        if request.execution_kind == "text":
            assert request.skip_legacy_text_cost is True
        self.attempts.append(request.retry_count)
        outcome = self.outcomes[len(self.attempts) - 1]
        if isinstance(outcome, ProviderExecutionError):
            raise outcome
        assert isinstance(outcome, ProviderExecutionResult)
        return outcome


class RecordingRunController:
    def __init__(self, *, cancel_on_check: int = 0) -> None:
        self.cancel_on_check = cancel_on_check
        self.cancel_checks = 0

    def cancel_if_requested(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
    ) -> bool:
        self.cancel_checks += 1
        if self.cancel_on_check == self.cancel_checks:
            repository.mark_run_canceled(run)
            return True
        return False

    def fail_run(
        self,
        repository: RuntimeRepository,
        run: RunRecord,
        **kwargs: Any,
    ) -> RunRecord:
        return repository.mark_run_failed(run, **kwargs)

    def succeed_run(
        self,
        repository: RuntimeRepository,
        run: RunRecord,
        **kwargs: Any,
    ) -> RunRecord:
        return repository.mark_run_succeeded(run, **kwargs)


@pytest.fixture
def database_url(tmp_path: Path) -> Iterator[str]:
    url = f"sqlite+pysqlite:///{tmp_path / 'runtime-provider-execution.sqlite3'}"
    init_schema(url)
    with get_session(url) as session:
        session.add(Site(site_id="site_alpha", name="Site Alpha", status="active"))
        session.commit()
    yield url
    dispose_engine(url)


def create_run(
    repository: RuntimeRepository,
    *,
    run_id: str,
    site_id: str = "site_alpha",
    policy: dict[str, Any] | None = None,
    execution_kind: str = "text",
    data_classification: str = "internal",
) -> RunRecord:
    return repository.create_run(
        run_id=run_id,
        site_id=site_id,
        account_id=None,
        subscription_id=None,
        plan_version_id=None,
        ability_name="npcink/test-provider-evidence",
        ability_family="text",
        skill_id="",
        workflow_id="",
        contract_version="v1",
        channel="openapi",
        execution_kind=execution_kind,
        execution_tier="cloud",
        execution_pattern="inline",
        data_classification=data_classification,
        profile_id="vision.default" if execution_kind == "vision" else "cloud.text-runtime",
        canonical_run_id=None,
        status="running",
        idempotency_key=f"idem-{run_id}",
        request_fingerprint=f"fingerprint-{run_id}",
        trace_id=f"trace-{run_id}",
        input_json={"messages": []},
        execution_input_ciphertext=None,
        policy_json=policy or {},
    )


def test_records_success_evidence_before_usage_with_all_fields(database_url: str) -> None:
    usage_recorder = RecordingUsageRecorder()
    service = RuntimeProviderExecutionService(usage_recorder=usage_recorder)
    command = ProviderCallEvidenceCommand(
        provider_id="provider_primary",
        model_id="model_primary",
        instance_id="instance_primary",
        region="test-region",
        latency_ms=73,
        tokens_in=11,
        tokens_out=7,
        cost=0.42,
        retry_count=1,
        fallback_used=True,
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(repository, run_id="run_success")
        provider_call = service.record_provider_call(
            repository=repository,
            run=run,
            command=command,
        )

        assert repository.list_provider_token_counts("other_run") == []
        counts = repository.list_provider_token_counts(run.run_id)
        assert counts == [(11, 7)]
        assert tuple(counts[0]._mapping) == ("tokens_in", "tokens_out")
        assert provider_call.id is not None
        assert (
            provider_call.run_id,
            provider_call.provider_id,
            provider_call.model_id,
            provider_call.instance_id,
            provider_call.region,
            provider_call.latency_ms,
            provider_call.tokens_in,
            provider_call.tokens_out,
            provider_call.cost,
            provider_call.retry_count,
            provider_call.fallback_used,
            provider_call.error_code,
        ) == (
            "run_success",
            "provider_primary",
            "model_primary",
            "instance_primary",
            "test-region",
            73,
            11,
            7,
            0.0,
            1,
            True,
            None,
        )
        assert usage_recorder.calls == [
            {
                "session": session,
                "run": run,
                "provider_call": provider_call,
                "usage_context": None,
            }
        ]
        assert repository.list_provider_calls(run.run_id) == [provider_call]


def test_records_error_evidence_and_passes_usage_context_unchanged(database_url: str) -> None:
    usage_recorder = RecordingUsageRecorder()
    service = RuntimeProviderExecutionService(usage_recorder=usage_recorder)
    usage_context = {
        "provider": "managed_search",
        "managed_source": "web_search",
        "intent": "research",
    }

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(repository, run_id="run_error")
        provider_call = service.record_provider_call(
            repository=repository,
            run=run,
            command=ProviderCallEvidenceCommand(
                provider_id="provider_search",
                model_id="model_search",
                instance_id="instance_search",
                region="search-region",
                latency_ms=901,
                tokens_in=3,
                tokens_out=0,
                cost=0.17,
                retry_count=2,
                fallback_used=False,
                error_code="provider.upstream_unavailable",
            ),
            usage_context=usage_context,
        )

        assert provider_call.error_code == "provider.upstream_unavailable"
        assert provider_call.latency_ms == 901
        assert provider_call.tokens_in == 3
        assert provider_call.tokens_out == 0
        assert provider_call.cost == 0
        assert provider_call.retry_count == 2
        assert provider_call.fallback_used is False
        assert usage_recorder.calls[0]["session"] is session
        assert usage_recorder.calls[0]["run"] is run
        assert usage_recorder.calls[0]["provider_call"] is provider_call
        assert usage_recorder.calls[0]["usage_context"] is usage_context


def provider_success(text: str) -> ProviderExecutionResult:
    return ProviderExecutionResult(
        output={"output_text": text},
        latency_ms=25,
        tokens_in=4,
        tokens_out=3,
        cost=0.2,
        reported_usage=NormalizedProviderUsage(4, 3, 4, 0, 0),
    )


def execution_service(
    *,
    providers: dict[str, SequenceProvider],
    controller: RecordingRunController,
    output_preparer: Any = None,
    output_finalizer: Any = None,
    usage_recorder: RecordingUsageRecorder | None = None,
) -> RuntimeProviderExecutionService:
    return RuntimeProviderExecutionService(
        usage_recorder=usage_recorder or RecordingUsageRecorder(),
        providers=providers,
        budget_guard=ProviderBudgetService(),
        run_controller=controller,
        input_preprocessor=lambda run, **kwargs: kwargs["input_payload"],
        output_preparer=output_preparer
        or (
            lambda run, **kwargs: ProviderOutputDecision(
                accepted=True,
                output=kwargs["provider_output"],
            )
        ),
        output_finalizer=output_finalizer or (lambda run, **kwargs: kwargs["provider_output"]),
    )


def execute_chain(
    service: RuntimeProviderExecutionService, *, repository: RuntimeRepository,
    run: RunRecord, candidates: list[Candidate], input_payload: dict[str, Any],
) -> None:
    # These engine tests start after routing. Freeze the same ordered inputs as admission.
    if run.execution_kind == "text":
        proofs = {
            c.instance_id: sha256(
                f"{c.provider_id}:{c.model_id}:{c.instance_id}:{c.endpoint_variant}".encode()
            ).hexdigest() for c in candidates
        }
        run.policy_json = {
            **run.policy_json,
            FROZEN_TEXT_ROUTES: proofs,
            "routing_explainability": {"candidate_order": [c.instance_id for c in candidates]},
            "routing_candidates": [{
                "provider_id": c.provider_id, "model_id": c.model_id,
                "instance_id": c.instance_id, "endpoint_variant": c.endpoint_variant,
                "context_window": c.context_window,
                TEXT_PRICE_CNY: {
                    "unit": CNY_TEXT_PRICE_UNIT, "source": "operator_text_price_cny",
                    "revision": "fixture", "route_fingerprint": proofs[c.instance_id],
                    "price_input": 2, "price_output": 8,
                    "price_cache_read": 0.04, "price_cache_write": 3,
                },
            } for c in candidates],
        }
    if run.execution_kind == "text":
        limits = {"daily_cny": 1, "monthly_cny": 10}
        repository.session.merge(ServiceSetting(
            setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
            enabled=True, status="ready", config_json={"providers": {
                c.provider_id: limits for c in candidates
            }},
        ))
        repository.session.flush()
    service.execute_candidate_chain(
        repository=repository, run=run, candidates=candidates, input_payload=input_payload,
    )


def test_text_without_frozen_quote_never_dispatches(database_url: str) -> None:
    provider = SequenceProvider("primary", [provider_success("must not run")])
    service = execution_service(
        providers={"primary": provider}, controller=RecordingRunController(),
    )
    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(repository, run_id="run_missing_quote")
        service.execute_candidate_chain(
            repository=repository, run=run, input_payload={"input": "short"},
            candidates=[Candidate("primary", "model", "instance")],
        )
        assert (run.status, run.error_code) == ("failed", "provider.budget_configuration_missing")
        assert not provider.attempts and not repository.list_provider_calls(run.run_id)
        assert session.scalar(select(ProviderBudgetClaim)) is None


def test_candidate_engine_retries_then_falls_back_and_succeeds(database_url: str) -> None:
    primary = SequenceProvider(
        "primary",
        [
            ProviderExecutionError("provider.rate_limited", "retry"),
            ProviderExecutionError("provider.rate_limited", "fallback"),
        ],
    )
    fallback = SequenceProvider("fallback", [provider_success("fallback result")])
    controller = RecordingRunController()
    service = execution_service(
        providers={"primary": primary, "fallback": fallback},
        controller=controller,
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            run_id="run_retry_fallback",
            policy={"allow_fallback": True, "max_retries": 1, "timeout_ms": 500},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[
                Candidate("primary", "model-primary", "instance-primary"),
                Candidate("fallback", "model-fallback", "instance-fallback"),
            ],
            input_payload={"messages": []},
        )

        assert controller.cancel_checks == 3
        assert primary.attempts == [0, 1]
        assert fallback.attempts == [0]
        assert run.status == "succeeded"
        assert run.selected_provider_id == "fallback"
        assert run.fallback_used is True
        assert [call.retry_count for call in repository.list_provider_calls(run.run_id)] == [
            0,
            1,
            0,
        ]


@pytest.mark.parametrize("kind", ["text", "vision"])
def test_context_preflight_skips_small_model_and_falls_back_without_upstream_call(
    database_url: str, kind: str,
) -> None:
    primary = SequenceProvider("primary", [provider_success("must not run")])
    fallback = SequenceProvider("fallback", [provider_success("fallback result")])
    usage_recorder = RecordingUsageRecorder()
    service = execution_service(
        providers={"primary": primary, "fallback": fallback},
        controller=RecordingRunController(),
        usage_recorder=usage_recorder,
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            execution_kind=kind,
            run_id="run_context_preflight_fallback",
            policy={"allow_fallback": True, "max_retries": 2},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[
                Candidate(
                    "primary",
                    "small-model",
                    "small-instance",
                    endpoint_variant="responses",
                    context_window=100,
                ),
                Candidate(
                    "fallback",
                    "large-model",
                    "large-instance",
                    endpoint_variant="responses",
                    context_window=200,
                ),
            ],
            input_payload={"input": "a" * 300, "max_output_tokens": 20},
        )

        assert primary.attempts == []
        assert fallback.attempts == [0]
        assert run.status == "succeeded"
        assert run.selected_provider_id == "fallback"
        provider_calls = repository.list_provider_calls(run.run_id)
        if kind == "text":
            assert [(c.provider_id, c.error_code) for c in provider_calls] == [("fallback", None)]
            assert usage_recorder.amounts == [0.000032]
            claims = list(session.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2 and all(c.provider_id == "fallback" for c in claims)
            return
        assert [call.error_code for call in provider_calls] == [
            "provider.context_overflow",
            None,
        ]
        assert provider_calls[0].tokens_in == 0
        assert provider_calls[0].cost == 0
        assert usage_recorder.calls[0]["usage_context"] == {
            "context_preflight": "rejected",
            "estimated_input_tokens": 75,
            "requested_output_tokens": 20,
            "context_safety_margin_tokens": 16,
            "estimated_total_tokens": 111,
            "context_window": 100,
        }
        assert usage_recorder.calls[1]["usage_context"] == {
            "context_preflight": "accepted",
            "estimated_input_tokens": 75,
            "requested_output_tokens": 20,
            "context_safety_margin_tokens": 16,
            "estimated_total_tokens": 111,
            "context_window": 200,
        }


@pytest.mark.parametrize("source, estimated_tokens", [("a" * 300, 75), ("文😀" * 25000, 50000)])
@pytest.mark.parametrize("kind", ["text", "vision"])
def test_context_preflight_fails_closed_without_rewriting_or_upstream_usage(
    database_url: str, kind: str,
    source: str,
    estimated_tokens: int,
) -> None:
    provider = SequenceProvider("primary", [provider_success("must not run")])
    usage_recorder = RecordingUsageRecorder()
    service = execution_service(
        providers={"primary": provider},
        controller=RecordingRunController(),
        usage_recorder=usage_recorder,
    )
    input_payload = {"input": source, "max_output_tokens": 20}
    original_payload = dict(input_payload)

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            execution_kind=kind,
            run_id="run_context_preflight_fail_closed",
            policy={"allow_fallback": False, "max_retries": 2},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[
                Candidate(
                    "primary",
                    "small-model",
                    "small-instance",
                    endpoint_variant="responses",
                    context_window=100,
                ),
            ],
            input_payload=input_payload,
        )

        assert provider.attempts == []
        assert input_payload == original_payload
        assert run.status == "failed"
        assert run.error_code == "provider.context_overflow"
        provider_calls = repository.list_provider_calls(run.run_id)
        if kind == "text":
            assert provider_calls == [] and usage_recorder.calls == []
            assert session.scalar(select(ProviderBudgetClaim)) is None
            return
        assert len(provider_calls) == 1
        assert provider_calls[0].tokens_in == 0
        assert provider_calls[0].tokens_out == 0
        assert provider_calls[0].cost == 0
        assert provider_calls[0].retry_count == 0
        assert provider_calls[0].fallback_used is False
        assert usage_recorder.calls[0]["usage_context"] == {
            "context_preflight": "rejected",
            "estimated_input_tokens": estimated_tokens,
            "requested_output_tokens": 20,
            "context_safety_margin_tokens": 16,
            "estimated_total_tokens": estimated_tokens + 36,
            "context_window": 100,
        }
        assert "input" not in usage_recorder.calls[0]["usage_context"]


@pytest.mark.parametrize("kind", ["text", "vision"])
def test_provider_result_passes_cache_usage_context_to_metering(
    database_url: str, kind: str,
) -> None:
    provider = SequenceProvider(
        "primary",
        [
            ProviderExecutionResult(
                output={"output_text": "cached result"},
                latency_ms=25,
                tokens_in=1000,
                tokens_out=50,
                cost=0.004,
                uncached_input_tokens=100,
                cache_read_tokens=800,
                cache_write_tokens=100,
                reasoning_tokens=20,
                cost_estimate_mode="cache_rates",
                reported_usage=NormalizedProviderUsage(1000, 50, 100, 800, 100, 20),
            )
        ],
    )
    usage_recorder = RecordingUsageRecorder()
    service = execution_service(
        providers={"primary": provider},
        controller=RecordingRunController(),
        usage_recorder=usage_recorder,
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(repository, execution_kind=kind, run_id="run_cache_metering")
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[Candidate("primary", "model", "instance")],
            input_payload={"input": "short"},
        )

        assert run.status == "succeeded"
        assert usage_recorder.calls[0]["usage_context"] == {
            "input_tokens_uncached": 100,
            "cache_read_tokens": 800,
            "cache_write_tokens": 100,
            "reasoning_tokens": 20,
            **({"cache_hit_ratio": 0.8, "cost_estimate_mode": "cache_rates"}
               if kind == "vision" else {}),
        }
        assert usage_recorder.amounts == ([0.000932] if kind == "text" else [])
        claims = list(session.scalars(select(ProviderBudgetClaim)))
        if kind == "text":
            assert len(claims) == 2
            assert {(c.unit, c.status, c.actual_cost) for c in claims} == {
                ("CNY", "reconciled", 0.000932),
            }
        else:
            # Vision sample execution is offline-only until a native CNY quote exists.
            assert claims == []


def test_candidate_engine_stops_on_nonfallbackable_error(database_url: str) -> None:
    primary = SequenceProvider(
        "primary",
        [ProviderExecutionError("provider.invalid_request", "invalid", retryable=False)],
    )
    fallback = SequenceProvider("fallback", [provider_success("must not run")])
    service = execution_service(
        providers={"primary": primary, "fallback": fallback},
        controller=RecordingRunController(),
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            run_id="run_nonfallbackable",
            policy={"allow_fallback": True, "max_retries": 2},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[
                Candidate("primary", "model-primary", "instance-primary"),
                Candidate("fallback", "model-fallback", "instance-fallback"),
            ],
            input_payload={},
        )

        assert primary.attempts == [0]
        assert fallback.attempts == []
        assert run.status == "failed"
        assert run.error_code == "provider.invalid_request"


def test_candidate_engine_canonicalizes_image_provider_errors_before_persistence(
    database_url: str,
) -> None:
    leaked_message = (
        "UPSTREAM-PRIVATE-PROMPT-ECHO "
        "https://images.provider.test/generated.png?sig=secret "
        "b64_json=c2Vuc2l0aXZlLWltYWdl"
    )
    primary = SequenceProvider(
        "primary",
        [ProviderExecutionError("provider.upstream_error", leaked_message, retryable=False)],
    )
    service = execution_service(
        providers={"primary": primary},
        controller=RecordingRunController(),
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            run_id="run_image_provider_error",
            execution_kind="image_generation",
            policy={"allow_fallback": False},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[Candidate("primary", "model-primary", "instance-primary")],
            input_payload={"prompt": "A private product concept"},
        )

        assert run.status == "failed"
        assert run.error_code == "provider.upstream_error"
        assert run.error_message == IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
        assert leaked_message not in (run.error_message or "")


def test_candidate_engine_redacts_no_store_provider_error_before_persistence(
    database_url: str,
) -> None:
    leaked_message = "AUDIT_PRIVATE_NOTE alice@example.com"
    primary = SequenceProvider(
        "primary",
        [ProviderExecutionError("provider.invalid_request", leaked_message, retryable=False)],
    )
    service = execution_service(
        providers={"primary": primary},
        controller=RecordingRunController(),
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            run_id="run_no_store_provider_error",
            policy={"allow_fallback": False, "storage_mode": "no_store"},
            data_classification="pii",
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[Candidate("primary", "model-primary", "instance-primary")],
            input_payload={"messages": [{"role": "user", "content": leaked_message}]},
        )

        assert run.status == "failed"
        assert run.error_code == "provider.invalid_request"
        assert run.error_message == "runtime execution failed"
        assert leaked_message not in (run.error_message or "")


def test_candidate_engine_canonicalizes_vision_provider_errors_before_persistence(
    database_url: str,
) -> None:
    leaked_message = "data:image/png;base64,c2Vuc2l0aXZlLWltYWdl private prompt"
    primary = SequenceProvider(
        "primary",
        [ProviderExecutionError("provider.upstream_error", leaked_message, retryable=False)],
    )
    service = execution_service(
        providers={"primary": primary},
        controller=RecordingRunController(),
    )

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            run_id="run_vision_provider_error",
            execution_kind="vision",
            policy={"allow_fallback": False},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[Candidate("primary", "model-primary", "instance-primary")],
            input_payload={"source_artifact_id": "artifact_private"},
        )

        assert run.status == "failed"
        assert run.error_code == "provider.upstream_error"
        assert run.error_message == VISION_PROVIDER_ERROR_MESSAGE
        assert leaked_message not in (run.error_message or "")


@pytest.mark.parametrize("kind", ["text", "vision"])
def test_candidate_engine_rejected_output_falls_back(database_url: str, kind: str) -> None:
    primary = SequenceProvider("primary", [provider_success("reject")])
    fallback = SequenceProvider("fallback", [provider_success("accept")])
    usage_recorder = RecordingUsageRecorder()

    def prepare_output(run: RunRecord, **kwargs: Any) -> ProviderOutputDecision:
        output = kwargs["provider_output"]
        if output["output_text"] == "reject":
            return ProviderOutputDecision(
                accepted=False,
                output=output,
                error_code="provider.output_quality_rejected",
                error_message="empty output",
                usage_context={"output_quality_reason": "test_rejected_shape"},
            )
        return ProviderOutputDecision(
            accepted=True, output=output, usage_context={"not_a_rejection": True},
        )

    service = execution_service(
        providers={"primary": primary, "fallback": fallback},
        controller=RecordingRunController(),
        output_preparer=prepare_output,
        usage_recorder=usage_recorder,
    )
    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            execution_kind=kind,
            run_id="run_rejected_fallback",
            policy={"allow_fallback": True},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[
                Candidate("primary", "model-primary", "instance-primary"),
                Candidate("fallback", "model-fallback", "instance-fallback"),
            ],
            input_payload={},
        )

        assert run.status == "succeeded"
        calls = repository.list_provider_calls(run.run_id)
        assert [call.error_code for call in calls] == [
            "provider.output_quality_rejected",
            None,
        ]
        assert calls[1].fallback_used is True
        assert [(call.tokens_in, call.tokens_out, call.cost) for call in calls] == [
            (4, 3, 0), (4, 3, 0),
        ]
        assert len(usage_recorder.calls) == 2
        if kind == "text":
            assert usage_recorder.amounts == [0.000032, 0.000032]
            assert [c["usage_context"] for c in usage_recorder.calls] == [
                {"input_tokens_uncached": 4, "cache_read_tokens": 0, "cache_write_tokens": 0},
            ] * 2
            return
        assert usage_recorder.calls[1]["usage_context"] == {}
        assert usage_recorder.calls[0]["usage_context"] == {
            "output_quality_reason": "test_rejected_shape",
        }


def test_candidate_engine_rejected_output_retries_before_success(database_url: str) -> None:
    primary = SequenceProvider(
        "primary",
        [provider_success("reject"), provider_success("accept")],
    )
    service = execution_service(
        providers={"primary": primary},
        controller=RecordingRunController(),
        output_preparer=lambda run, **kwargs: ProviderOutputDecision(
            accepted=kwargs["provider_output"]["output_text"] == "accept",
            output=kwargs["provider_output"],
            error_code="provider.output_quality_rejected",
            error_message="empty output",
        ),
    )
    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository,
            run_id="run_rejected_retry",
            policy={"allow_fallback": False, "max_retries": 1},
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[Candidate("primary", "model-primary", "instance-primary")],
            input_payload={},
        )

        assert run.status == "succeeded"
        calls = repository.list_provider_calls(run.run_id)
        assert len(calls) == 2
        assert calls[0].error_code == "provider.output_quality_rejected"
        assert calls[0].retry_count == 0
        assert calls[1].error_code is None
        assert calls[1].retry_count == 1


def test_finalization_failure_follows_success_evidence_and_cancel_stops_attempts(
    database_url: str,
) -> None:
    media_candidate = ProviderMediaCandidate(
        index=1,
        content_bytes=b"generated-image-bytes",
        source_url=None,
        image_output_hosts=(),
        claimed_mime_type="image/png",
        revised_prompt="A refined image prompt.",
        claimed_width=64,
        claimed_height=48,
    )
    provider = SequenceProvider(
        "primary",
        [
            ProviderExecutionResult(
                output={"artifact_type": "image_generation_candidates"},
                media_candidates=(media_candidate,),
                latency_ms=25,
                tokens_in=4,
                tokens_out=0,
                cost=0.2,
            )
        ],
    )
    fallback_provider = SequenceProvider("fallback", [provider_success("must not run")])
    received_candidates: list[tuple[ProviderMediaCandidate, ...]] = []
    usage_recorder = RecordingUsageRecorder()

    def fail_finalization(run: RunRecord, **kwargs: Any) -> dict[str, Any]:
        received_candidates.append(kwargs["media_candidates"])
        raise ProviderOutputFinalizationError("artifact.materialization_failed", "failed")

    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(repository, run_id="run_finalization_failure")
        run.policy_json = {"allow_fallback": True}
        service = execution_service(
            providers={"primary": provider, "fallback": fallback_provider},
            controller=RecordingRunController(),
            output_finalizer=fail_finalization,
            usage_recorder=usage_recorder,
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[
                Candidate("primary", "model", "instance"),
                Candidate("fallback", "fallback-model", "fallback-instance"),
            ],
            input_payload={},
        )
        assert run.status == "failed"
        assert run.error_code == "artifact.materialization_failed"
        assert received_candidates == [(media_candidate,)]
        assert fallback_provider.attempts == []
        provider_calls = repository.list_provider_calls(run.run_id)
        assert len(provider_calls) == 1
        assert provider_calls[0].error_code is None
        assert len(usage_recorder.calls) == 1
        assert usage_recorder.calls[0]["provider_call"] is provider_calls[0]

        canceled_provider = SequenceProvider("cancel", [provider_success("unused")])
        canceled_run = create_run(repository, run_id="run_canceled")
        canceled_service = execution_service(
            providers={"cancel": canceled_provider},
            controller=RecordingRunController(cancel_on_check=1),
        )
        execute_chain(
            canceled_service,
            repository=repository,
            run=canceled_run,
            candidates=[Candidate("cancel", "model", "instance")],
            input_payload={},
        )
        assert canceled_run.status == "canceled"
        assert canceled_provider.attempts == []


@pytest.mark.parametrize("empty", [False, True])
def test_cancel_before_retry_or_empty_chain(database_url: str, empty: bool) -> None:
    provider = SequenceProvider(
        "primary", [ProviderExecutionError("provider.rate_limited", "retry")]
    )
    controller = RecordingRunController(cancel_on_check=1 if empty else 2)
    service = execution_service(providers={"primary": provider}, controller=controller)
    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository, run_id="run_cancel_before_retry", policy={"max_retries": 1},
            execution_kind="vision" if empty else "text",
        )
        execute_chain(
            service, repository=repository, run=run, input_payload={},
            candidates=[] if empty else [Candidate("primary", "model", "instance")],
        )
        assert run.status == "canceled"
        assert provider.attempts == ([] if empty else [0])


def test_error_evidence_uses_only_measured_latency() -> None:
    candidate = Candidate("provider", "model", "instance")
    error = ProviderExecutionError("provider.timeout", "timeout", usage_context={"latency_ms": 99})
    assert ProviderCallEvidenceCommand.from_error(candidate, error).latency_ms == 0
    error.latency_ms = 375
    assert ProviderCallEvidenceCommand.from_error(candidate, error).latency_ms == 375


def test_provider_evidence_command_is_frozen() -> None:
    command = ProviderCallEvidenceCommand(
        provider_id="provider",
        model_id="model",
        instance_id="instance",
        region="region",
        latency_ms=1,
        tokens_in=2,
        tokens_out=3,
        cost=0.1,
        retry_count=0,
        fallback_used=False,
    )

    with pytest.raises(FrozenInstanceError):
        command.retry_count = 1  # type: ignore[misc]


def test_provider_execution_module_and_service_keep_the_extraction_boundary() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    module_path = repository_root / "app/domain/runtime/provider_execution.py"
    service_path = repository_root / "app/domain/runtime/service.py"
    module_tree = ast.parse(module_path.read_text(encoding="utf-8"))
    service_tree = ast.parse(service_path.read_text(encoding="utf-8"))

    imported_modules = {
        node.module or "" for node in ast.walk(module_tree) if isinstance(node, ast.ImportFrom)
    }
    imported_modules.update(
        alias.name
        for node in ast.walk(module_tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    )
    forbidden_prefixes = (
        "app.domain.runtime.service",
        "app.domain.commercial",
        "app.domain.routing",
        "app.domain.wordpress",
        "app.domain.audio_generation",
        "app.domain.image_",
        "app.domain.media_",
        "app.domain.runtime.callback_delivery",
        "app.core.config",
        "fastapi",
    )
    assert not {
        module
        for module in imported_modules
        if any(module.startswith(prefix) for prefix in forbidden_prefixes)
    }

    direct_repository_calls = 0
    direct_commercial_calls = 0
    extracted_calls = 0
    delegates_candidates = False
    service_provider_execute_calls = 0
    for node in ast.walk(service_tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "repository"
            and node.func.attr == "record_provider_call"
        ):
            direct_repository_calls += 1
        if (
            isinstance(node.func.value, ast.Attribute)
            and isinstance(node.func.value.value, ast.Name)
            and node.func.value.value.id == "self"
            and node.func.value.attr == "commercial_service"
            and node.func.attr == "record_provider_call_usage"
        ):
            direct_commercial_calls += 1
        if (
            isinstance(node.func.value, ast.Attribute)
            and isinstance(node.func.value.value, ast.Name)
            and node.func.value.value.id == "self"
            and node.func.value.attr == "provider_execution_service"
        ):
            if node.func.attr == "record_provider_call":
                extracted_calls += 1
            if node.func.attr == "execute_candidate_chain":
                delegates_candidates = True
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "provider"
            and node.func.attr == "execute"
        ):
            service_provider_execute_calls += 1

    assert direct_repository_calls == 0
    assert direct_commercial_calls == 0
    # Search, knowledge embedding, and both outcomes of image context evidence.
    assert extracted_calls == 4
    # Only reviewed translation may delegate to the metered image-prompt helper.
    (prompt_call,) = [
        node for node in ast.walk(service_tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "execute_image_prompt"
    ]
    translation = next(
        node for node in ast.walk(service_tree) if isinstance(node, ast.FunctionDef)
        and node.name == "_translate_reviewed_image_prompt"
    )
    assert prompt_call in ast.walk(translation)
    search = next(node for node in ast.walk(service_tree) if isinstance(node, ast.FunctionDef)
                  and node.name == "_execute_managed_web_search")
    (search_call,) = [
        node
        for node in ast.walk(search)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "record_provider_call"
    ]
    assert any(arg.arg == "native_settlement" for arg in search_call.keywords)
    # Source success and failure now share one metering call inside the live CNY settlement.
    source_tree = ast.parse((repository_root / "app/domain/image_sources/service.py").read_text())
    source_calls = [
        node for node in ast.walk(source_tree) if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"record_provider_call", "record_provider_call_usage"}
    ]
    source_call, = source_calls
    assert ast.unparse(source_call.func) == "execution.record_provider_call"
    assert any(arg.arg == "native_settlement" for arg in source_call.keywords)
    assert delegates_candidates
    assert service_provider_execute_calls == 0
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "provider"
        and node.func.attr == "execute"
        for node in ast.walk(module_tree)
    )


@pytest.mark.parametrize("reason", ["length", "max_tokens", "unknown", "responses_incomplete"])
def test_wordpress_partial_output_is_failed_once_with_usage(database_url: str, reason: str) -> None:
    result = provider_success("a partial paragraph")
    result.finish_reason = reason
    result.tokens_in, result.tokens_out, result.cost = 100, 50, 0.25
    result.reported_usage = NormalizedProviderUsage(100, 50, 100, 0, 0)
    outcome = result
    if reason == "responses_incomplete":
        outcome = ProviderExecutionError(
            "provider.output_contract_invalid", "incomplete", tokens_in=100,
            reported_usage=result.reported_usage,
            tokens_out=50, cost=0.25, usage_context={"response_status": "incomplete"},
        )
    primary = SequenceProvider("primary", [outcome])
    fallback = SequenceProvider("fallback", [provider_success("must not run")])
    recorder = RecordingUsageRecorder()
    from app.domain.wordpress_ai_connector.runtime import WordPressOperationRuntime

    runtime = WordPressOperationRuntime()
    service = execution_service(
        providers={"primary": primary, "fallback": fallback},
        controller=RecordingRunController(),
        usage_recorder=recorder,
        output_preparer=lambda run, **kwargs: runtime.prepare_provider_output(**kwargs),
    )
    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository, run_id="run_partial", policy={"allow_fallback": True, "max_retries": 2}
        )
        execute_chain(
            service,
            repository=repository,
            run=run,
            candidates=[Candidate("primary", "m", "i"), Candidate("fallback", "m", "fallback-i")],
            input_payload={
                "input": "original",
                "metadata": {
                    "source_surface": "wordpress_ai_connector",
                    "task": "text_generation",
                },
            },
        )
        assert run.status == "failed" and run.error_code == "provider.output_incomplete"
        assert primary.attempts == [0] and fallback.attempts == []
        assert run.result_json is None
        calls = repository.list_provider_calls(run.run_id)
        assert len(calls) == 1
        assert calls[0].tokens_out == 50 and calls[0].cost == 0
        assert recorder.amounts == [0.0006]


@pytest.mark.parametrize("terminal", ["provider.output_incomplete", "provider.output_too_large"])
def test_terminal_output_rejection_keeps_the_actual_slot_without_resending(
    database_url: str, terminal: str,
) -> None:
    backup = SequenceProvider("backup", [provider_success("rejected")])
    service = execution_service(
        providers={"backup": backup}, controller=RecordingRunController(),
        output_preparer=lambda run, **kw: ProviderOutputDecision(
            accepted=False, output={}, error_code=terminal, error_message="rejected",
        ),
    )
    with get_session(database_url) as session:
        repository = RuntimeRepository(session)
        run = create_run(
            repository, run_id="run_rejected_backup",
            policy={"allow_fallback": True, "max_retries": 1},
        )
        execute_chain(
            service,
            repository=repository, run=run, input_payload={},
            candidates=[
                Candidate("missing", "m1", "i1"), Candidate("backup", "m2", "i2"),
                Candidate("unused", "m3", "i3"),
            ],
        )
        assert run.status == "failed" and run.error_code == terminal
        assert (run.selected_provider_id, run.selected_model_id, run.selected_instance_id) == (
            "backup", "m2", "i2",
        )
        assert run.fallback_used is True and backup.attempts == [0]
        assert [c.error_code for c in repository.list_provider_calls(run.run_id)] == [terminal]
