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
    require_request_context_budget,
)
from app.adapters.providers.compatibility import NormalizedProviderUsage, has_media_input
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import get_session
from app.core.error_taxonomy import PROVIDER_BUDGET_DISPATCH_REPLAYED, get_error_taxonomy
from app.core.models import ProviderCallRecord, RunRecord
from app.domain.article_review.identity import ABILITY as ARTICLE_REVIEW_ABILITY
from app.domain.hosted_model_defaults import (
    requires_native_image_pricing,
    requires_native_text_pricing,
)
from app.domain.runtime.models import model_max_retries, model_timeout_ms
from app.domain.runtime.provider_budget import (
    NativeTextBudgetAttempt,
    NativeTextBudgetClaimReceipt,
    NativeTextBudgetSettlement,
    ProviderBudgetClaimReceipt,
    ProviderBudgetService,
    has_saved_text_price_cny,
)
from app.domain.site_knowledge.vector_profile_contract import SITE_KNOWLEDGE_VECTOR_PROVIDER_ID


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

    @classmethod
    def from_result(
        cls, candidate: ProviderCandidate, result: ProviderExecutionResult, *,
        retry_count: int = 0, fallback_used: bool = False, error_code: str | None = None,
        budget_claim_ids: tuple[str, ...] = (),
    ) -> ProviderCallEvidenceCommand:
        # A rejected output is still a completed call with the original cost and latency.
        return cls(
            provider_id=candidate.provider_id, model_id=candidate.model_id,
            instance_id=candidate.instance_id, region=candidate.region,
            latency_ms=result.latency_ms, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
            cost=result.cost, retry_count=retry_count, fallback_used=fallback_used,
            error_code=error_code, budget_claim_ids=budget_claim_ids,
        )

    @classmethod
    def from_error(
        cls, candidate: ProviderCandidate, error: ProviderExecutionError, *,
        timeout_ms: int, retry_count: int = 0, fallback_used: bool = False,
        budget_claim_ids: tuple[str, ...] = (),
    ) -> ProviderCallEvidenceCommand:
        return cls(
            provider_id=candidate.provider_id, model_id=candidate.model_id,
            instance_id=candidate.instance_id, region=candidate.region,
            latency_ms=timeout_ms if error.error_code == "provider.timeout" else 0,
            tokens_in=max(0, int(error.tokens_in or 0)),
            tokens_out=max(0, int(error.tokens_out or 0)),
            cost=max(0.0, float(error.cost or 0.0)),
            retry_count=retry_count, fallback_used=fallback_used,
            error_code=error.error_code, budget_claim_ids=budget_claim_ids,
        )


class ProviderUsageRecorder(Protocol):
    def record_provider_call_usage(
        self,
        *,
        session: Session,
        run: RunRecord,
        provider_call: ProviderCallRecord,
        usage_context: dict[str, object] | None = None,
        native_settlement: NativeTextBudgetSettlement | None = None,
    ) -> None: ...


class ProviderBudgetGuard(Protocol):
    def require_fresh_source_group(
        self, *, session: Session, run: RunRecord, provider_ids: tuple[str, ...],
    ) -> None: ...

    def claim_for_dispatch(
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

    def execute_image_prompt(
        self, *, repository: RuntimeRepository, run: RunRecord, candidate: ProviderCandidate,
        provider: ProviderAdapter, request: ProviderExecutionRequest,
    ) -> ProviderExecutionResult:
        retry = request.retry_count
        session = repository.session
        if self.needs_text_budget(request.profile_id, "text", [candidate]):
            budget = self.native_guard()
            receipt = budget.claim_native_text(
                session=session, run=run, provider_id=candidate.provider_id, request=request,
            )
            dispatch = receipt.require_dispatch()
            session.commit()
            try:
                outcome: ProviderExecutionResult | ProviderExecutionError = provider.execute(
                    dispatch
                )
            except ProviderExecutionError as error:
                outcome = error
            self.record_native_text_call(
                repository=repository, run=run, budget=budget, candidate=candidate,
                receipt=receipt, outcome=outcome, retry_count=retry,
            )
        else:
            # Unbound local samples only; no configured adapter can enter here.
            try:
                outcome = self.execute_provider(
                    provider, request, session=session, run=run, provider_id=candidate.provider_id,
                )
                command = ProviderCallEvidenceCommand.from_result(
                    candidate, outcome, retry_count=retry
                )
            except ProviderExecutionError as error:
                if error.error_code == PROVIDER_BUDGET_DISPATCH_REPLAYED:
                    raise
                outcome = error
                command = ProviderCallEvidenceCommand.from_error(
                    candidate,
                    error,
                    timeout_ms=request.timeout_ms,
                    retry_count=retry,
                )
            self.record_provider_call(
                repository=repository, run=run, command=command,
                usage_context={"source_type": "image_prompt_translation"}
                if request.ability_name == "npcink-cloud/image-prompt-translation" else None,
            )
        if isinstance(outcome, ProviderExecutionError):
            raise outcome
        return outcome

    def execute_embedding_segment(
        self, *, database_url: str, request: ProviderExecutionRequest, frozen_quote: dict[str, Any],
    ) -> ProviderExecutionResult:
        provider_id = SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        provider = self.providers.get(provider_id)
        with get_session(database_url) as session:
            run = session.get(RunRecord, request.run_id)
            if (run is None or provider is None or not isinstance(run.policy_json, dict)
                    or run.policy_json.get("embedding_price_cny") != frozen_quote):
                raise ProviderExecutionError(
                    "provider.budget_configuration_missing",
                    "missing embedding parent or provider",
                    retryable=False,
                )
            settle = self.native_guard().claim_embedding_segment(
                session=session, run=run, request=request, provider=provider,
            )
            session.commit()
            try:
                outcome: ProviderExecutionResult | ProviderExecutionError = provider.execute(
                    request
                )
            except ProviderExecutionError as error:
                outcome = error
            usage = outcome.reported_usage
            if usage is not None and (not usage.is_complete() or usage.output_tokens):
                usage = None
            with settle(usage) as proof:
                self.record_provider_call(
                    repository=RuntimeRepository(session), run=run, native_settlement=proof,
                    command=ProviderCallEvidenceCommand(
                        provider_id, request.model_id, request.instance_id, "unspecified",
                        outcome.latency_ms if isinstance(outcome, ProviderExecutionResult) else 0,
                        usage.total_input_tokens if usage else 0, 0, 0, 0, False,
                        outcome.error_code if isinstance(outcome, ProviderExecutionError) else None,
                    ),
                )
            session.commit()
            if isinstance(outcome, ProviderExecutionError):
                raise outcome
            return outcome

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
            claim = self.budget_guard.claim_for_dispatch(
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
        assessment = require_request_context_budget(request)
        return assessment.usage_context() if assessment is not None else None

    def record_native_text_call(
        self, *, repository: RuntimeRepository, run: RunRecord, budget: ProviderBudgetService,
        candidate: ProviderCandidate, receipt: NativeTextBudgetClaimReceipt,
        outcome: ProviderExecutionResult | ProviderExecutionError,
        retry_count: int = 0, fallback_used: bool = False,
        output_decision: ProviderOutputDecision | None = None,
    ) -> ProviderCallRecord:
        """Settle one already-dispatched CNY attempt in isolation, not legacy cost or metadata."""
        attempt = NativeTextBudgetAttempt(
            candidate.provider_id, candidate.model_id, candidate.instance_id, retry_count,
        )
        image = candidate.endpoint_variant == "image_generations" and requires_native_image_pricing(
            run.profile_id, run.execution_kind
        )
        usage = None if image else outcome.reported_usage
        if not isinstance(usage, NormalizedProviderUsage) or not usage.is_complete():
            usage = None
        dispatch_request = None if receipt.replayed else receipt.dispatch_request
        transaction = budget.native_image_settlement(
            session=repository.session, run=run, attempt=attempt, receipt=receipt, outcome=outcome,
        ) if image else budget.native_text_settlement(
            session=repository.session, run=run, attempt=attempt, claim_ids=receipt.claim_ids,
            endpoint_variant=candidate.endpoint_variant, dispatch_request=dispatch_request,
            usage=usage,
        )
        with transaction as settlement:
            if settlement.replayed:
                prior = repository.get_native_budget_call(run.run_id, settlement.day_claim_id)
                if prior is None or attempt != NativeTextBudgetAttempt(
                    prior.provider_id, prior.model_id, prior.instance_id, prior.retry_count,
                ):
                    raise ValueError("CNY settlement has no matching call evidence")
                return prior
            context: dict[str, object] = {}
            if not image and run.execution_kind in ("image_generation", "image_source"):
                context["source_type"] = (
                    "image_prompt_translation"
                    if run.execution_kind == "image_generation"
                    else "image_prompt_planner"
                )
            if image and isinstance(outcome, ProviderExecutionResult):
                context["image_model_evidence"] = outcome.image_model_evidence
            if usage is not None:
                context.update({
                    "input_tokens_uncached": usage.uncached_input_tokens,
                    "cache_read_tokens": usage.cache_read_tokens,
                    "cache_write_tokens": usage.cache_write_tokens,
                })
                if usage.reasoning_tokens:
                    context["reasoning_tokens"] = usage.reasoning_tokens
            if isinstance(outcome, ProviderExecutionError):
                error_code: str | None = outcome.error_code
                latency = (dispatch_request.timeout_ms if error_code == "provider.timeout"
                           and dispatch_request is not None else 0)
            else:
                error_code = (output_decision.error_code
                              if output_decision is not None and not output_decision.accepted
                              else None)
                latency = outcome.latency_ms
            command = ProviderCallEvidenceCommand(
                provider_id=attempt.provider_id, model_id=attempt.model_id,
                instance_id=attempt.instance_id, region=candidate.region, latency_ms=latency,
                tokens_in=usage.total_input_tokens if usage is not None else 0,
                tokens_out=usage.output_tokens if usage is not None else 0,
                cost=0, retry_count=retry_count, fallback_used=fallback_used, error_code=error_code,
            )
            return self.record_provider_call(
                repository=repository, run=run, command=command,
                usage_context=context, native_settlement=settlement,
            )

    def record_provider_call(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
        command: ProviderCallEvidenceCommand,
        usage_context: dict[str, object] | None = None,
        native_settlement: NativeTextBudgetSettlement | None = None,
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
            # The legacy column is not monetary evidence. Only CNY settlements write money.
            cost=command.cost if native_settlement is not None else 0.0,
            retry_count=command.retry_count,
            fallback_used=command.fallback_used,
            error_code=command.error_code,
        )
        self.usage_recorder.record_provider_call_usage(
            session=repository.session,
            run=run,
            provider_call=provider_call,
            usage_context=usage_context,
            native_settlement=native_settlement,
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

    def native_guard(self) -> ProviderBudgetService:
        budget = self.budget_guard
        if not isinstance(budget, ProviderBudgetService):
            raise ProviderExecutionError(
                "provider.budget_configuration_missing",
                "CNY chain requires a provider budget guard",
                retryable=False,
            )
        return budget

    def validate_native_image_admission(
        self,
        *,
        session: Session,
        policy: dict[str, object],
        candidates: Sequence[ProviderCandidate],
        count: object,
    ) -> None:
        budget = self.native_guard()
        rows = policy.get("routing_candidates")
        evidence = policy.get("routing_explainability")
        if (
            type(count) is not int or count != 1 or not candidates or not isinstance(rows, list)
            or len(rows) != len(candidates) or not isinstance(evidence, dict)
            or evidence.get("candidate_order") != [c.instance_id for c in candidates]
        ):
            raise ProviderExecutionError(
                "provider.invalid_request", "expected the frozen single-image chain"
            )
        for c in candidates:
            if c.endpoint_variant != "image_generations":
                raise ProviderExecutionError(
                    "provider.invalid_request", "expected an image generation endpoint"
                )
            budget.validate_image_route(
                session,
                policy,
                NativeTextBudgetAttempt(c.provider_id, c.model_id, c.instance_id, 0),
                self.providers.get(c.provider_id),
            )
        budget.native_limits(session, (c.provider_id for c in candidates))

    def needs_text_budget(
        self, profile_id: str, execution_kind: str, candidates: Sequence[ProviderCandidate],
    ) -> bool:
        # Production execution adapters carry their DB connection identity. A missing
        # quote or stripped queue proof must not turn a managed route into a sample.
        return requires_native_text_pricing(profile_id, execution_kind) or (
            execution_kind == "text" and any(
                getattr(self.providers.get(c.provider_id), "connection_route", None) is not None
                for c in candidates
            )
        )

    def _require_native_text_chain(
        self, *, execution_kind: str, policy: dict[str, object],
        candidates: Sequence[ProviderCandidate],
    ) -> ProviderBudgetService:
        budget = self.native_guard()
        budget.validate_native_text_chain(
            execution_kind=execution_kind, policy=policy, routes=[
                (NativeTextBudgetAttempt(c.provider_id, c.model_id, c.instance_id, 0),
                 c.endpoint_variant, c.context_window) for c in candidates
            ],
        )
        return budget

    def validate_native_text_admission(
        self, *, session: Session, execution_kind: str, policy: dict[str, object],
        candidates: Sequence[ProviderCandidate],
    ) -> None:
        budget = self._require_native_text_chain(
            execution_kind=execution_kind, policy=policy, candidates=candidates,
        )
        budget.native_limits(session, (c.provider_id for c in candidates))

    def execute_candidate_chain(
        self,
        *,
        repository: RuntimeRepository,
        run: RunRecord,
        candidates: Sequence[ProviderCandidate],
        input_payload: dict[str, Any],
        finalization_context: object | None = None,
    ) -> None:
        controller = self.run_controller
        if (
            controller is None
            or self.input_preprocessor is None
            or self.output_preparer is None
            or self.output_finalizer is None
        ):
            raise RuntimeError("provider candidate execution callbacks are not configured")

        def fail_candidate(
            candidate: ProviderCandidate | None, fallback_used: bool, code: str, message: str,
        ) -> None:
            controller.fail_run(
                repository, run, error_code=code, error_message=message,
                provider_id=candidate.provider_id if candidate else None,
                model_id=candidate.model_id if candidate else None,
                instance_id=candidate.instance_id if candidate else None,
                fallback_used=fallback_used,
            )

        policy = run.policy_json if isinstance(run.policy_json, dict) else {}
        native_budget: ProviderBudgetService | None = None
        native_image = requires_native_image_pricing(run.profile_id, run.execution_kind)
        if native_image:
            try:
                # Admission/worker checked the chain; each reservation rechecks its actual target.
                native_budget = self.native_guard()
            except ProviderExecutionError as error:
                fail_candidate(
                    None, False, error.error_code, IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
                )
                return
        elif (
            self.needs_text_budget(run.profile_id, run.execution_kind, candidates)
            or has_saved_text_price_cny(policy)
            or any(
                getattr(c, "text_price_cny", None) is not None
                or getattr(c, "image_price_cny", None) is not None
                for c in candidates
            )
        ):
            # A required CNY chain may never fall through to legacy dispatch.
            try:
                native_budget = self._require_native_text_chain(
                    execution_kind=run.execution_kind, policy=policy, candidates=candidates,
                )
            except ProviderExecutionError as error:
                fail_candidate(
                    None, False, error.error_code, self._safe_error_message(run, error.message)
                )
                return
        input_payload = self.input_preprocessor(
            run,
            repository=repository,
            input_payload=input_payload,
            policy=policy,
        )
        if run.status == "failed":
            return
        if run.execution_kind == "text" and has_media_input(input_payload):
            fail_candidate(
                None,
                False,
                "runtime.text_media_not_allowed",
                "Text requests cannot carry media input",
            )
            return
        allow_fallback = bool(policy.get("allow_fallback", True))
        connector_primary = policy.get("connector_primary_instance_id")
        max_retries = model_max_retries(policy)
        timeout_ms = model_timeout_ms(policy)
        last_error_code = "runtime.execute_failed"
        last_error_message = "runtime execution failed"
        last_fallback_used = False
        last_candidate: ProviderCandidate | None = None
        remaining_ms = timeout_ms
        deadline_ns: int | None = None

        if controller.cancel_if_requested(repository=repository, run=run):
            return

        first_instances: dict[tuple[str, str], str] = {}
        for candidate_index, candidate in enumerate(candidates):
            # Keep the old key for the first slot of each provider/model, so a
            # saved attempt cannot be revived. Other instances use bounded keys.
            first_instance = first_instances.setdefault(
                (candidate.provider_id, candidate.model_id), candidate.instance_id,
            )
            budget_attempt_id = (
                ""
                if candidate.instance_id == first_instance
                else f"instance:{candidate.instance_id}"
            )
            fallback_used = (
                candidate.instance_id != connector_primary
                if connector_primary else candidate_index > 0
            )
            for retry_count in range(max_retries + 1):
                if controller.cancel_if_requested(repository=repository, run=run):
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
                    fail_candidate(candidate, fallback_used, last_error_code, last_error_message)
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
                    context_window=candidate.context_window,
                    price_input=candidate.price_input,
                    price_output=candidate.price_output,
                    price_cache_read=candidate.price_cache_read,
                    price_cache_write=candidate.price_cache_write,
                    retry_count=retry_count,
                    budget_attempt_id=budget_attempt_id,
                )
                budget_claim: ProviderBudgetClaimReceipt | None = None
                native_receipt: NativeTextBudgetClaimReceipt | None = None
                if self.budget_guard is not None:
                    try:
                        if native_budget is not None:
                            native_receipt = (
                                native_budget.claim_native_image(
                                    session=repository.session,
                                    run=run,
                                    adapter=provider,
                                    request=provider_request,
                                )
                                if native_image
                                else native_budget.claim_native_text(
                                    session=repository.session,
                                    run=run,
                                    provider_id=candidate.provider_id,
                                    request=provider_request,
                                )
                            )
                            provider_request = native_receipt.require_dispatch()
                        else:
                            budget_claim = self.budget_guard.claim_for_dispatch(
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
                        fail_candidate(
                            candidate, fallback_used, last_error_code, last_error_message,
                        )
                        return
                preflight_usage_context: dict[str, object] | None = None
                try:
                    if native_receipt is None:  # native reservation already checked this request
                        preflight_usage_context = self.enforce_context_budget(provider_request)
                    # Checkpoint admission, reservations and earlier attempt evidence;
                    # the open Session acquires a new connection only after Provider I/O.
                    repository.session.commit()
                    now_ns = monotonic_ns()
                    if deadline_ns is None:
                        deadline_ns = now_ns + timeout_ms * 1_000_000
                    remaining_ms = (deadline_ns - now_ns) // 1_000_000
                    if remaining_ms <= 0:
                        if native_receipt is not None and native_budget is not None:
                            native_budget.release_native_text_before_dispatch(
                                session=repository.session,
                                run=run,
                                claim_ids=native_receipt.claim_ids,
                                attempt=NativeTextBudgetAttempt(
                                    candidate.provider_id,
                                    candidate.model_id,
                                    candidate.instance_id,
                                    retry_count,
                                ),
                            )
                        elif self.budget_guard is not None and budget_claim is not None:
                            self.budget_guard.reconcile(
                                session=repository.session,
                                claim_ids=budget_claim.claim_ids,
                                actual_cost_usd=0.0,
                            )
                        break
                    provider_request.timeout_ms = remaining_ms
                    provider_result = provider.execute(provider_request)
                    if native_image and (
                        native_receipt is None
                        or not provider_result.confirms_single_image(
                            native_receipt.estimated_cost_cny
                        )
                    ):
                        raise ProviderExecutionError(
                            "provider.output_contract_invalid",
                            IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE,
                            retryable=False,
                        )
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
                    if native_receipt is not None and native_budget is not None:
                        self.record_native_text_call(
                            repository=repository,
                            run=run,
                            budget=native_budget,
                            candidate=candidate,
                            receipt=native_receipt,
                            outcome=error,
                            retry_count=retry_count,
                            fallback_used=fallback_used,
                        )
                    else:
                        self.record_provider_call(
                            repository=repository, run=run,
                            command=ProviderCallEvidenceCommand.from_error(
                                candidate, error, timeout_ms=provider_request.timeout_ms,
                                retry_count=retry_count, fallback_used=fallback_used,
                                budget_claim_ids=budget_claim.claim_ids if budget_claim else (),
                            ),
                            usage_context=error.usage_context,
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
                    fail_candidate(candidate, fallback_used, last_error_code, last_error_message)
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
                # With no vendor model echo, only a fully materialized image proves a result.
                await_image = (
                    native_image and provider_result.image_model_evidence == "direct_request"
                )
                if native_receipt is not None and native_budget is not None:
                    if not await_image or not decision.accepted:
                        self.record_native_text_call(
                            repository=repository,
                            run=run,
                            budget=native_budget,
                            candidate=candidate,
                            receipt=native_receipt,
                            outcome=provider_result
                            if not await_image
                            else ProviderExecutionError(
                                decision.error_code, IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
                            ),
                            output_decision=decision,
                            retry_count=retry_count,
                            fallback_used=fallback_used,
                        )
                else:
                    self.record_provider_call(
                        repository=repository, run=run,
                        command=ProviderCallEvidenceCommand.from_result(
                            candidate, provider_result, retry_count=retry_count,
                            fallback_used=fallback_used,
                            error_code=None if decision.accepted else decision.error_code,
                            budget_claim_ids=budget_claim.claim_ids if budget_claim else (),
                        ),
                        usage_context={
                            **(preflight_usage_context or {}), **provider_result.usage_context(),
                            **(decision.usage_context or {} if not decision.accepted else {}),
                        },
                    )
                if not decision.accepted:
                    if decision.error_code not in {
                        "provider.output_incomplete",
                        "provider.output_too_large",
                    }:
                        if retry_count < max_retries:
                            continue
                        if allow_fallback and not connector_primary:
                            break
                    fail_candidate(candidate, fallback_used, last_error_code, last_error_message)
                    return

                failure = None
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
                    failure = error
                if await_image and native_receipt is not None and native_budget is not None:
                    self.record_native_text_call(
                        repository=repository,
                        run=run,
                        budget=native_budget,
                        candidate=candidate,
                        receipt=native_receipt,
                        outcome=provider_result
                        if failure is None
                        else ProviderExecutionError(
                            failure.error_code, IMAGE_GENERATION_PROVIDER_ERROR_MESSAGE
                        ),
                        retry_count=retry_count,
                        fallback_used=fallback_used,
                    )
                if failure is not None:
                    fail_candidate(
                        candidate, fallback_used, failure.error_code,
                        self._safe_error_message(run, failure.message),
                    )
                    return
                controller.succeed_run(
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
        fail_candidate(last_candidate, last_fallback_used, last_error_code, last_error_message)

    @staticmethod
    def _sanitize_review_error(run: RunRecord, error: ProviderExecutionError) -> None:
        if run.ability_name == ARTICLE_REVIEW_ABILITY:
            # Upstream error prose/metadata may echo the submitted article.
            error.message = "article review provider request failed"
            error.usage_context = {}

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
