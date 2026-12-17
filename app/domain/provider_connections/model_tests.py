"""Bounded, exact-model Admin diagnostics; never mutate routing or capability evidence."""

from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.compatibility import NormalizedProviderUsage, single_user_input
from app.adapters.providers.registry import (
    build_provider_adapter_from_connection,
    execution_connections_by_provider,
)
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    ProviderConnection,
    RunRecord,
)
from app.domain.catalog.pricing import TEXT_PRICE_CNY, read_text_price_cny
from app.domain.model_capabilities.evidence import (
    text_dispatch_fingerprint,
    verified_route_instance_ids,
)
from app.domain.provider_connections.cost_evidence import has_connection_cost_evidence
from app.domain.provider_connections.model_allowlist import (
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.model_identity import (
    connection_model_namespace,
    resolve_catalog_model_id,
    resolve_runtime_model_id,
)
from app.domain.provider_connections.service import ProviderConnectionAdminError
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget import (
    NativeTextBudgetAttempt,
    ProviderBudgetService,
)
from app.domain.runtime.provider_budget_policy import has_cny_budget_marker

MODEL_TEST_MAX_OUTPUT_TOKENS = 2048


class ModelTestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    model_id: str = Field(min_length=1, max_length=191)
    capability: Literal["text", "vision"] = "text"
    prompt: str = Field(min_length=1, max_length=4000)


def execute_model_test(
    settings: Settings,
    connection_id: str,
    payload: ModelTestInput,
    test_id: str,
) -> dict[str, Any]:
    with get_session(settings.database_url) as session:
        connection = session.get(ProviderConnection, connection_id)
        if connection is None:
            raise ProviderConnectionAdminError(
                "provider_connection.not_found",
                "Supplier not found.",
                status_code=404,
            )
        config = connection.config_json if isinstance(connection.config_json, dict) else {}
        metadata = connection.metadata_json if isinstance(connection.metadata_json, dict) else {}
        provider_id = str(config.get("provider_id") or connection_id).strip()
        # Test exactly the saved connection, not the union of all suppliers' choices.
        allowlist = provider_model_allowlist_from_connections([connection])
        prefix = connection_model_namespace(provider_id, config, connection.provider_type)
        model_id = resolve_catalog_model_id(payload.model_id, prefix)
        if not connection.enabled or not allowlist.allows(
            provider_id=provider_id, model_id=model_id,
        ):
            raise ProviderConnectionAdminError(
                "model_test.model_not_enabled",
                "Save and enable this model first.",
                status_code=409,
            )
        model = session.get(CatalogModel, model_id)
        instances = session.scalars(
            select(CatalogInstance)
            .where(
                CatalogInstance.provider_id == provider_id,
                CatalogInstance.model_id == model_id,
            )
            .limit(2)
        ).all()
        if (
            model is None
            or model.provider_id != provider_id
            or model.status != "available"
            or model.is_deprecated
            or model.feature not in {"text", "vision"}
            or len(instances) != 1 or instances[0].health_status == "unhealthy"
        ):
            raise ProviderConnectionAdminError(
                "model_test.catalog_unconfirmed",
                "Fetch the account catalog before testing.",
                status_code=409,
            )
        instance = instances[0]
        repository = CatalogRepository(session)
        sources = execution_connections_by_provider(repository.list_enabled_provider_connections())
        route = provider_connection_route(connection)
        binding = text_dispatch_fingerprint(instance, route)
        quote = read_text_price_cny(model.raw_json)
        unavailable = ProviderConnectionAdminError(
            "model_test.native_pricing_unavailable",
            "Testing requires a verified Responses text route and a matching CNY budget.",
            status_code=409,
        )
        if (
            payload.capability != "text" or model.feature != "text"
            or instance.endpoint_variant != "responses" or not binding
            or sources.get(provider_id) != [connection] or not (connection.base_url or "").strip()
            or has_connection_cost_evidence(config, metadata)
            or has_cny_budget_marker(config) or has_cny_budget_marker(metadata)
            or not quote or quote.get("source") != "operator_text_price_cny"
            or quote.get("revision") != model.revision or quote.get("route_fingerprint") != binding
            or instance.instance_id not in verified_route_instance_ids(
                repository, instances=[instance], capability="text",
                route_identities={provider_id: route},
            )
        ):
            raise unavailable
        adapter = build_provider_adapter_from_connection(settings, connection)
        if adapter is None:
            raise ProviderConnectionAdminError(
                "model_test.provider_unavailable",
                "Supplier is unavailable.",
                status_code=409,
            )
        if (
            getattr(adapter, "provider_id", None) != provider_id
            or getattr(adapter, "provider_connection_id", None) != connection_id
            or getattr(adapter, "connection_route", None) != route
            or str(getattr(adapter, "base_url", "")).rstrip("/")
            != connection.base_url.strip().rstrip("/")
        ):
            raise unavailable
        request = ProviderExecutionRequest(
            run_id=test_id,
            site_id="admin-model-test",
            ability_name="admin.model-test",
            profile_id="admin.model-test",
            execution_kind=payload.capability,
            model_id=model_id,
            instance_id=instance.instance_id,
            endpoint_variant=instance.endpoint_variant,
            trace_id=uuid4().hex,
            input_payload={
                **single_user_input(instance.endpoint_variant, payload.prompt, None),
                "params": {"max_tokens": MODEL_TEST_MAX_OUTPUT_TOKENS},
            },
            policy={
                "allow_fallback": False,
                "admin_model_test": True,
                "retry_max": 0,
                "max_output_tokens": MODEL_TEST_MAX_OUTPUT_TOKENS,
            },
            timeout_ms=60_000,
            context_window=model.context_window,
        )
        instance_id = instance.instance_id
        attempt = NativeTextBudgetAttempt(provider_id, model_id, instance_id, 0)
        budget = ProviderBudgetService()
        run = RunRecord(
            run_id=test_id, site_id=request.site_id, ability_name=request.ability_name,
            profile_id=request.profile_id, execution_kind="text",
            policy_json={
                **request.policy,
                FROZEN_TEXT_ROUTES: {instance_id: binding},
                "routing_explainability": {"candidate_order": [instance_id]},
                "routing_candidates": [{
                    "provider_id": provider_id, "model_id": model_id, "instance_id": instance_id,
                    "endpoint_variant": request.endpoint_variant,
                    "context_window": model.context_window,
                    TEXT_PRICE_CNY: quote,
                }],
            },
        )
        try:
            claim = budget.claim_native_text(
                session=session, run=run, provider_id=provider_id, request=request,
            )
            dispatch = claim.require_dispatch()
        except ProviderExecutionError as error:
            if error.error_code == "provider.budget_configuration_missing":
                raise unavailable from error
            raise
        session.commit()
        usage = None
        try:
            result = adapter.execute(dispatch)
            reported = result.output.get("reported_model_id")
            reported_model = reported.strip() if isinstance(reported, str) else None
            if reported_model and reported_model != resolve_runtime_model_id(model_id, prefix):
                raise ProviderExecutionError(
                    "model_test.model_mismatch", "Supplier returned a different model.",
                )
            usage = result.reported_usage
        except ProviderExecutionError as error:
            usage = error.reported_usage
            raise
        finally:
            if not isinstance(usage, NormalizedProviderUsage) or not usage.is_complete():
                usage = None
            with budget.native_text_settlement(
                session=session, run=run, attempt=attempt, claim_ids=claim.claim_ids,
                usage=usage, endpoint_variant=dispatch.endpoint_variant, dispatch_request=dispatch,
            ):
                pass
            session.commit()
        output = str(result.output.get("output_text") or result.output.get("text") or "").strip()
        if not output and result.finish_reason != "length":
            raise ProviderExecutionError("model_test.empty_output", "No text was returned.")
        return {
            "test_id": test_id,
            "provider_id": provider_id,
            "model_id": model_id,
            "instance_id": instance_id,
            "requested_model_id": model_id,
            "reported_model_id": reported_model or None,
            "capability": payload.capability,
            "output_text": output[:32_000],
            "latency_ms": result.latency_ms,
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "reasoning_tokens": result.reasoning_tokens,
            "max_output_tokens": MODEL_TEST_MAX_OUTPUT_TOKENS,
            "finish_reason": result.finish_reason,
            "fallback_count": 0,
        }
