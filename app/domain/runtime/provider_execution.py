from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from time import monotonic_ns
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE,
    VISION_PROVIDER_ERROR_MESSAGE,
    ProviderAdapter,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
    ProviderMediaCandidate,
    known_provider_cost_usd,
)
from app.adapters.providers.compatibility import assess_context_budget
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.error_taxonomy import get_error_taxonomy
from app.core.models import ProviderCallRecord, RunRecord
from app.domain.article_review.identity import ABILITY as ARTICLE_REVIEW_ABILITY
from app.domain.runtime.provider_budget import (
    ProviderBudgetClaimReceipt,
)


@dataclass(frozen=True, slots=True)
class ProviderCallEvidenceCommand:
    provider_id: str
    model_id: str
    instance_id: str
    region: str
    latency_ms: int
    tokens_in: int
    tokens_out: int
    cost: float
    retry_count: int
    fallback_used: bool
    error_code: str | None = None
    budget_claim_ids: tuple[str, ...] = ()


class ProviderUsageRecorder(Protocol):
    def record_provider_call_usage(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_call: ProviderCallRecord,
        usage_context: dict[str, object] | None = None,
    ) -> None: ...


class ProviderBudgetGuard(Protocol):
    def claim_before_dispatch(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_id: str,
        model_id: str,
        request: ProviderExecutionRequest,
    ) -> ProviderBudgetClaimReceipt | None: ...

    def reconcile(
        self,
        *,
        session: Session,
        claim_ids: tuple[str, ...],
        actual_cost_usd: float | None,
    ) -> None: ...


class ProviderCandidate(Protocol):
    provider_id: str
    model_id: str
    instance_id: str
    endpoint_variant: str
    region: str
    context_window: int | None
    price_input: float | None
    price_output: float | None
    price_cache_read: float | None
    price_cache_write: float | None


@dataclass(frozen=True, slots=True)
class ProviderOutputDecision:
    accepted: bool
    output: dict[str, Any]
    error_code: str = ""
    error_message: str = ""
    usage_context: dict[str, object] = field(default_factory=dict)


class ProviderOutputFinalizationError(RuntimeError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


class RuntimeRunController(Protocol):
    def cancel_if_requested(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
    ) -> bool: ...

    def fail_run(
        self,
        repository: RuntimeRepository,
        run: RunRecord,
        *,
        error_code: str,
        error_message: str,
        provider_id: str | None = None,
        model_id: str | None = None,
        instance_id: str | None = None,
        fallback_used: bool | None = None,
    ) -> RunRecord: ...

    def succeed_run(
        self,
        repository: RuntimeRepository,
        run: RunRecord,
        *,
        result_json: dict[str, Any],
        provider_id: str,
        model_id: str,
        instance_id: str,
        fallback_used: bool,
    ) -> RunRecord: ...


class ProviderInputPreprocessor(Protocol):
    def __call__(
        self,
        run: RunRecord,
        *,
        repository: RuntimeRepository,
        input_payload: dict[str, Any],
        policy: dict[str, object],
    ) -> dict[str, Any]: ...


class ProviderOutputPreparer(Protocol):
    def __call__(
        self,
        run: RunRecord,
        *,
        input_payload: dict[str, Any],
        provider_output: dict[str, Any],
        finish_reason: str | None = None,
    ) -> ProviderOutputDecision: ...


class ProviderOutputFinalizer(Protocol):
    def __call__(
        self,
        run: RunRecord,
        *,
        repository: RuntimeRepository,
        input_payload: dict[str, Any],
        provider_output: dict[str, Any],
        media_candidates: tuple[ProviderMediaCandidate, ...],
        policy: dict[str, object],
        finalization_context: object | None,
    ) -> dict[str, Any]: ...


class RuntimeProviderExecutionService:
    def __init__(
        self,
        *,
        usage_recorder: ProviderUsageRecorder,
        providers: Mapping[str, ProviderAdapter] | None = None,
        run_controller: RuntimeRunController | None = None,
        input_preprocessor: ProviderInputPreprocessor | None = None,
        output_preparer: ProviderOutputPreparer | None = None,
        output_finalizer: ProviderOutputFinalizer | None = None,
        budget_guard: ProviderBudgetGuard | None = None,
    ) -> None:
        self.usage_recorder = usage_recorder
        self.providers = providers or {}
        self.run_controller = run_controller
        self.input_preprocessor = input_preprocessor
        self.output_preparer = output_preparer
        self.output_finalizer = output_finalizer
        self.budget_guard = budget_guard

    def execute_provider(
        self,
        provider: ProviderAdapter,
        request: ProviderExecutionRequest,
        *,
        session: Session | None = None,
        run: RunRecord | None = None,
        provider_id: str | None = None,
    ) -> ProviderExecutionResult:
        claim_ids: tuple[str, ...] = ()
        if self.budget_guard is not None:
            if session is None or run is None:
                raise ProviderExecutionError(
                    "provider.budget_configuration_missing",
                    "provider budget guard requires session and run for direct dispatch",
                    retryable=False,
                )
            claim = self.budget_guard.claim_before_dispatch(
                session=session,
                run=run,
                provider_id=provider_id or str(getattr(provider, "provider_id", "")),
                model_id=request.model_id,
                request=request,
            )
            if claim is not None:
                claim_ids = claim.claim_ids
        if session is not None:
            # Admission and spend reservations must survive an uncertain dispatch.
            # Return the pooled connection and row locks before Provider I/O.
            session.commit()
        try:
            result = provider.execute(request)
        except ProviderExecutionError:
            if self.budget_guard is not None and claim_ids and session is not None:
                self.budget_guard.reconcile(
                    session=session,
                    claim_ids=claim_ids,
                    actual_cost_usd=None,
                )
            raise
        if self.budget_guard is not None and claim_ids and session is not None:
            self.budget_guard.reconcile(
                session=session,
                claim_ids=claim_ids,
                actual_cost_usd=result.budget_cost_usd(),
            )
        return result

    @staticmethod
    def enforce_context_budget(
        request: ProviderExecutionRequest,
    ) -> dict[str, object] | None:
        assessment = assess_context_budget(
            request.input_payload,
            context_window=request.context_window,
            execution_kind=request.execution_kind,
            endpoint_variant=request.endpoint_variant,
        )
        if assessment is None:
            return None
        if assessment.fits:
            return assessment.usage_context()
        raise ProviderExecutionError(
            "provider.context_overflow",
            "estimated context requirement exceeds the selected model budget",
            retryable=False,
            usage_context=assessment.usage_context(),
        )

    def record_provider_call(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
        command: ProviderCallEvidenceCommand,
        usage_context: dict[str, object] | None = None,
    ) -> ProviderCallRecord:
        provider_call = repository.record_provider_call(
            run_id=run.run_id,
            provider_id=command.provider_id,
            model_id=command.model_id,
            instance_id=command.instance_id,
            region=command.region,
            latency_ms=command.latency_ms,
            tokens_in=command.tokens_in,
            tokens_out=command.tokens_out,
            cost=command.cost,
            retry_count=command.retry_count,
            fallback_used=command.fallback_used,
            error_code=command.error_code,
        )
        self.usage_recorder.record_provider_call_usage(
            session=repository.session,
            run=run,
            provider_call=provider_call,
            usage_context=usage_context,
        )
        if self.budget_guard is not None and command.budget_claim_ids:
            unknown_cost = command.error_code in {
                "provider.timeout",
                "provider.network_error",
                "provider.upstream_error",
                "provider.upstream_unavailable",
            }
            self.budget_guard.reconcile(
                session=repository.session,
                claim_ids=command.budget_claim_ids,
                actual_cost_usd=None
                if unknown_cost
                else known_provider_cost_usd(
                    command.cost, str((usage_context or {}).get("cost_estimate_mode") or "")
                ),
            )
        return provider_call

    def execute_candidate_chain(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
        candidates: Sequence[ProviderCandidate],
        input_payload: dict[str, Any],
        finalization_context: object | None = None,
    ) -> None:
        if (
            self.run_controller is None
            or self.input_preprocessor is None
            or self.output_preparer is None
            or self.output_finalizer is None
        ):
            raise RuntimeError("provider candidate execution callbacks are not configured")

        policy = run.policy_json if isinstance(run.policy_json, dict) else {}
        input_payload = self.input_preprocessor(
            run,
            repository=repository,
            input_payload=input_payload,
            policy=policy,
        )
        if run.status == "failed":
            return
        allow_fallback = bool(policy.get("allow_fallback", True))
        connector_primary = policy.get("connector_primary_instance_id")
        max_retries = max(0, self._coerce_int(policy.get("max_retries"), default=0))
        execution_contract = policy.get("execution_contract")
        single_provider_attempt = (
            isinstance(execution_contract, dict)
            and execution_contract.get("single_provider_attempt") is True
        )
        timeout_ms = max(1, self._coerce_int(policy.get("timeout_ms"), default=30_000))
        last_error_code = "runtime.execute_failed"
        last_error_message = "runtime execution failed"
        last_fallback_used = False
        last_candidate: ProviderCandidate | None = None
        remaining_ms = timeout_ms
        deadline_ns: int | None = None

        if self.run_controller.cancel_if_requested(repository=repository, run=run):
            return

        for candidate_index, candidate in enumerate(candidates):
            fallback_used = (
                candidate.instance_id != connector_primary
                if connector_primary else candidate_index > 0
            )
            for retry_count in range(max_retries + 1):
                if self.run_controller.cancel_if_requested(repository=repository, run=run):
                    return
                if deadline_ns is not None:
                    remaining_ms = (deadline_ns - monotonic_ns()) // 1_000_000
                    if remaining_ms <= 0:
                        break
                provider = self.providers.get(candidate.provider_id)
                if provider is None:
                    last_candidate, last_fallback_used = candidate, fallback_used
                    last_error_code = "runtime.provider_not_configured"
                    last_error_message = (
                        f"provider adapter is not configured for {candidate.provider_id}"
                    )
                    if allow_fallback and get_error_taxonomy(last_error_code).fallback_eligible:
                        break
                    self.run_controller.fail_run(
                        repository,
                        run,
                        error_code=last_error_code,
                        error_message=last_error_message,
                        provider_id=candidate.provider_id,
                        model_id=candidate.model_id,
                        instance_id=candidate.instance_id,
                        fallback_used=fallback_used,
                    )
                    return

                provider_request = ProviderExecutionRequest(
                    run_id=run.run_id,
                    site_id=run.site_id,
                    ability_name=run.ability_name,
                    profile_id=run.profile_id,
                    execution_kind=run.execution_kind,
                    model_id=candidate.model_id,
                    instance_id=candidate.instance_id,
                    endpoint_variant=candidate.endpoint_variant,
                    trace_id=run.trace_id,
                    input_payload=input_payload,
                    policy=policy,
                    timeout_ms=remaining_ms,
                    contract_version=run.contract_version or "",
                    context_window=getattr(candidate, "context_window", None),
                    price_input=candidate.price_input,
                    price_output=candidate.price_output,
                    price_cache_read=getattr(candidate, "price_cache_read", None),
                    price_cache_write=getattr(candidate, "price_cache_write", None),
                    retry_count=retry_count,
                    single_provider_attempt=single_provider_attempt or bool(connector_primary),
                )
                budget_claim: ProviderBudgetClaimReceipt | None = None
                if self.budget_guard is not None:
                    try:
                        budget_claim = self.budget_guard.claim_before_dispatch(
                            session=repository.session,
                            run=run,
                            provider_id=candidate.provider_id,
                            model_id=candidate.model_id,
                            request=provider_request,
                        )
                    except ProviderExecutionError as error:
                        last_candidate, last_fallback_used = candidate, fallback_used
                        self._sanitize_review_error(run, error)
                        last_error_code = error.error_code
                        last_error_message = self._safe_error_message(run, error.message)
                        taxonomy = get_error_taxonomy(error.error_code)
                        if allow_fallback and not connector_primary and taxonomy.fallback_eligible:
                            break
                        self.run_controller.fail_run(
                            repository,
                            run,
                            error_code=last_error_code,
                            error_message=last_error_message,
                            provider_id=candidate.provider_id,
                            model_id=candidate.model_id,
                            instance_id=candidate.instance_id,
                            fallback_used=fallback_used,
                        )
                        return
                preflight_usage_context: dict[str, object] | None = None
                try:
                    preflight_usage_context = self.enforce_context_budget(provider_request)
                    # Checkpoint admission, reservations and earlier attempt evidence;
                    # the open Session acquires a new connection only after Provider I/O.
                    repository.session.commit()
                    now_ns = monotonic_ns()
                    if deadline_ns is None:
                        deadline_ns = now_ns + timeout_ms * 1_000_000
                    remaining_ms = (deadline_ns - now_ns) // 1_000_000
                    if remaining_ms <= 0:
                        if self.budget_guard is not None and budget_claim is not None:
                            self.budget_guard.reconcile(
                                session=repository.session,
                                claim_ids=budget_claim.claim_ids,
                                actual_cost_usd=0.0,
                            )
                        break
                    provider_request.timeout_ms = remaining_ms
                    provider_result = provider.execute(provider_request)
                except ProviderExecutionError as error:
                    last_candidate, last_fallback_used = candidate, fallback_used
                    response_status = (error.usage_context or {}).get("response_status")
                    if response_status in {
                        "incomplete",
                        "failed",
                        "cancelled",
                    }:
                        decision = self.output_preparer(
                            run,
                            input_payload=input_payload,
                            provider_output={
                                "response_status": response_status
                            },
                            finish_reason=str(response_status),
                        )
                        if decision.error_code == "provider.output_incomplete":
                            error.error_code = decision.error_code
                            error.retryable = False
                    if preflight_usage_context:
                        error.usage_context = {
                            **preflight_usage_context,
                            **(error.usage_context or {}),
                        }
                    self._sanitize_review_error(run, error)
                    self._record_attempt_error(
                        repository=repository,
                        run=run,
                        candidate=candidate,
                        retry_count=retry_count,
                        fallback_used=fallback_used,
                        timeout_ms=provider_request.timeout_ms,
                        error=error,
                        budget_claim_ids=budget_claim.claim_ids if budget_claim else (),
                    )
                    last_error_code = error.error_code
                    last_error_message = (
                        IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
                        if run.execution_kind == "image_generation"
                        else (
                            VISION_PROVIDER_ERROR_MESSAGE
                            if run.execution_kind == "vision"
                            else self._safe_error_message(run, error.message)
                        )
                    )
                    taxonomy = get_error_taxonomy(error.error_code)
                    if retry_count < max_retries and error.retryable and taxonomy.retryable:
                        continue
                    can_fallback = (
                        error.error_code == "provider.endpoint_not_found"
                        or (
                            error.error_code == "provider.upstream_unavailable"
                            and (error.usage_context or {}).get("upstream_http_status") == 503
                        )
                    ) if connector_primary else taxonomy.fallback_eligible
                    if allow_fallback and can_fallback:
                        break
                    self.run_controller.fail_run(
                        repository,
                        run,
                        error_code=last_error_code,
                        error_message=last_error_message,
                        provider_id=candidate.provider_id,
                        model_id=candidate.model_id,
                        instance_id=candidate.instance_id,
                        fallback_used=fallback_used,
                    )
                    return

                decision = self.output_preparer(
                    run,
                    input_payload=input_payload,
                    provider_output=provider_result.output,
                    finish_reason=provider_result.finish_reason,
                )
                if not decision.accepted:
                    last_candidate, last_fallback_used = candidate, fallback_used
                    last_error_code = decision.error_code
                    last_error_message = self._safe_error_message(run, decision.error_message)
                    self._record_attempt_result(
                        repository=repository,
                        run=run,
                        candidate=candidate,
                        retry_count=retry_count,
                        fallback_used=fallback_used,
                        provider_result=provider_result,
                        error_code=decision.error_code,
                        preflight_usage_context=preflight_usage_context,
                        output_usage_context=decision.usage_context,
                        budget_claim_ids=budget_claim.claim_ids if budget_claim else (),
                    )
                    if retry_count < max_retries and decision.error_code not in {
                        "provider.output_incomplete",
                        "provider.output_too_large",
                    }:
                        continue
                    if allow_fallback and not connector_primary and decision.error_code not in {
                        "provider.output_incomplete",
                        "provider.output_too_large",
                    }:
                        break
                    self.run_controller.fail_run(
                        repository,
                        run,
                        error_code=last_error_code,
                        error_message=last_error_message,
                        provider_id=candidate.provider_id,
                        model_id=candidate.model_id,
                        instance_id=candidate.instance_id,
                        fallback_used=fallback_used,
                    )
                    return

                self._record_attempt_result(
                    repository=repository,
                    run=run,
                    candidate=candidate,
                    retry_count=retry_count,
                    fallback_used=fallback_used,
                    provider_result=provider_result,
                    preflight_usage_context=preflight_usage_context,
                    budget_claim_ids=budget_claim.claim_ids if budget_claim else (),
                )
                try:
                    durable_result = self.output_finalizer(
                        run,
                        repository=repository,
                        input_payload=input_payload,
                        provider_output=decision.output,
                        media_candidates=provider_result.media_candidates,
                        policy=policy,
                        finalization_context=finalization_context,
                    )
                except ProviderOutputFinalizationError as error:
                    self.run_controller.fail_run(
                        repository,
                        run,
                        error_code=error.error_code,
                        error_message=self._safe_error_message(run, error.message),
                        provider_id=candidate.provider_id,
                        model_id=candidate.model_id,
                        instance_id=candidate.instance_id,
                        fallback_used=fallback_used,
                    )
                    return
                self.run_controller.succeed_run(
                    repository,
                    run,
                    result_json=durable_result,
                    provider_id=candidate.provider_id,
                    model_id=candidate.model_id,
                    instance_id=candidate.instance_id,
                    fallback_used=fallback_used,
                )
                return
            if remaining_ms <= 0 or not allow_fallback:
                break

        if remaining_ms <= 0:
            last_error_code = "provider.timeout"
            last_error_message = "provider execution time budget exhausted"
        self.run_controller.fail_run(
            repository,
            run,
            error_code=last_error_code,
            error_message=last_error_message,
            provider_id=last_candidate.provider_id if last_candidate else None,
            model_id=last_candidate.model_id if last_candidate else None,
            instance_id=last_candidate.instance_id if last_candidate else None,
            fallback_used=last_fallback_used,
        )

    @staticmethod
    def _sanitize_review_error(run: RunRecord, error: ProviderExecutionError) -> None:
        if run.ability_name == ARTICLE_REVIEW_ABILITY:
            # Upstream error prose/metadata may echo the submitted article.
            error.message = "article review provider request failed"
            error.usage_context = {}

    def _record_attempt_error(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
        candidate: ProviderCandidate,
        retry_count: int,
        fallback_used: bool,
        timeout_ms: int,
        error: ProviderExecutionError,
        budget_claim_ids: tuple[str, ...] = (),
    ) -> None:
        self.record_provider_call(
            repository=repository,
            run=run,
            command=ProviderCallEvidenceCommand(
                provider_id=candidate.provider_id,
                model_id=candidate.model_id,
                instance_id=candidate.instance_id,
                region=candidate.region,
                latency_ms=timeout_ms if error.error_code == "provider.timeout" else 0,
                tokens_in=max(0, int(error.tokens_in or 0)),
                tokens_out=max(0, int(error.tokens_out or 0)),
                cost=max(0.0, float(error.cost or 0.0)),
                retry_count=retry_count,
                fallback_used=fallback_used,
                error_code=error.error_code,
                budget_claim_ids=budget_claim_ids,
            ),
            usage_context=error.usage_context,
        )

    @staticmethod
    def _safe_error_message(run: RunRecord, message: str) -> str:
        """Keep payload text out of durable/public errors for no-store runs."""
        policy = run.policy_json if isinstance(run.policy_json, dict) else {}
        if str(policy.get("storage_mode") or "") == "no_store" or run.data_classification in {
            "pii",
            "secret",
        }:
            return "runtime execution failed"
        return message

    def _record_attempt_result(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
        candidate: ProviderCandidate,
        retry_count: int,
        fallback_used: bool,
        provider_result: ProviderExecutionResult,
        error_code: str | None = None,
        preflight_usage_context: dict[str, object] | None = None,
        output_usage_context: dict[str, object] | None = None,
        budget_claim_ids: tuple[str, ...] = (),
    ) -> None:
        usage_context = {
            **(preflight_usage_context or {}),
            **provider_result.usage_context(),
            **(output_usage_context or {}),
        }
        self.record_provider_call(
            repository=repository,
            run=run,
            command=ProviderCallEvidenceCommand(
                provider_id=candidate.provider_id,
                model_id=candidate.model_id,
                instance_id=candidate.instance_id,
                region=candidate.region,
                latency_ms=provider_result.latency_ms,
                tokens_in=provider_result.tokens_in,
                tokens_out=provider_result.tokens_out,
                cost=provider_result.cost,
                retry_count=retry_count,
                fallback_used=fallback_used,
                error_code=error_code,
                budget_claim_ids=budget_claim_ids,
            ),
            usage_context=usage_context,
        )

    @staticmethod
    def _coerce_int(value: object | None, *, default: int) -> int:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                return default
        return default
