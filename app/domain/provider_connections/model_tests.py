"""Bounded, exact-model Admin diagnostics; never mutate routing or capability evidence."""

from __future__ import annotations

import base64
import binascii
import warnings
from io import BytesIO
from typing import Any, Literal
from uuid import uuid4

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError, ProviderExecutionRequest
from app.adapters.providers.registry import (
    build_provider_adapter_from_connection,
)
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
)
from app.domain.catalog.pricing import catalog_cache_price, read_text_price_cny
from app.domain.provider_connections.cost_evidence import native_quote_overrides
from app.domain.provider_connections.model_allowlist import (
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.model_identity import (
    connection_model_namespace,
    resolve_catalog_model_id,
)
from app.domain.provider_connections.service import ProviderConnectionAdminError
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from app.domain.runtime.provider_budget_policy import (
    has_cny_budget_marker,
    invalid_native_budget_container,
)

MODEL_TEST_MAX_OUTPUT_TOKENS = 2048


class ModelTestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    model_id: str = Field(min_length=1, max_length=191)
    capability: Literal["text", "vision"] = "text"
    prompt: str = Field(min_length=1, max_length=4000)
    image_data_url: str | None = Field(default=None, max_length=700_000)

    @model_validator(mode="after")
    def validate_image_mode(self) -> ModelTestInput:
        if self.capability == "text" and self.image_data_url is not None:
            raise ValueError("Images are only accepted for vision tests")
        return self


def test_image_data_url(value: str | None) -> str:
    """Decode and sanitize a bounded upload. Never fetch operator-supplied URLs."""
    if value is None:
        image = Image.new("RGB", (256, 256), (255, 0, 0))
    else:
        try:
            header, encoded = value.split(",", 1)
            if header not in {
                "data:image/png;base64",
                "data:image/jpeg;base64",
                "data:image/webp;base64",
            }:
                raise ValueError("unsupported image")
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) > 512 * 1024:
                raise ValueError("image too large")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(raw)) as uploaded:
                    if uploaded.width * uploaded.height > 4_000_000:
                        raise ValueError("image dimensions too large")
                    uploaded.load()
                    image = uploaded.convert("RGB")
        except (
            ValueError,
            binascii.Error,
            OSError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ) as error:
            raise ProviderConnectionAdminError(
                "model_test.invalid_image",
                "Use a PNG, JPEG or WebP up to 512 KB / 4 MP.",
                status_code=422,
            ) from error
    image.thumbnail((1024, 1024))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def execute_model_test(
    settings: Settings,
    connection_id: str,
    payload: ModelTestInput,
    test_id: str,
) -> dict[str, Any]:
    image_url = (
        test_image_data_url(payload.image_data_url) if payload.capability == "vision" else None
    )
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
        instance = session.scalar(
            select(CatalogInstance)
            .where(
                CatalogInstance.provider_id == provider_id,
                CatalogInstance.model_id == model_id,
            )
            .order_by(CatalogInstance.is_default.desc(), CatalogInstance.instance_id)
        )
        if (
            model is None
            or model.provider_id != provider_id
            or model.status != "available"
            or model.is_deprecated
            or model.feature not in {"text", "vision"}
            or instance is None
        ):
            raise ProviderConnectionAdminError(
                "model_test.catalog_unconfirmed",
                "Fetch the account catalog before testing.",
                status_code=409,
            )
        budget_setting = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        same_provider_connections = [
            row for row in session.scalars(select(ProviderConnection))
            if (
                row.connection_id == provider_id
                or (
                    isinstance(row.config_json, dict)
                    and str(row.config_json.get("provider_id") or row.connection_id).strip()
                    == provider_id
                )
            )
        ]
        cost_containers = [config, metadata]
        cost_containers.extend(
            container
            for row in same_provider_connections
            for container in (row.config_json, row.metadata_json)
            if isinstance(container, dict)
        )
        setting_config = budget_setting.config_json if budget_setting is not None else {}
        has_native_budget = False
        if invalid_native_budget_container(setting_config):
            # A malformed native-shaped root is not a missing USD policy; fail
            # closed for this attempted provider.
            has_native_budget = True
        else:
            setting_providers = setting_config.get("providers", {})
            if provider_id in setting_providers:
                current_setting_budget = setting_providers[provider_id]
                has_native_budget = (
                    not isinstance(current_setting_budget, dict)
                    or has_cny_budget_marker(current_setting_budget)
                )
        has_native_budget = has_native_budget or any(
            has_cny_budget_marker(container)
            or (
                "spend_budget" in container
                and not isinstance(container["spend_budget"], dict)
            )
            for container in cost_containers
            if isinstance(container, dict)
        )
        has_native_quote = (
            read_text_price_cny(model.raw_json) is not None
            or any(bool(native_quote_overrides(container)) for container in cost_containers)
        )
        if has_native_budget or has_native_quote:
            raise ProviderConnectionAdminError(
                "model_test.native_pricing_unavailable",
                "Model tests do not estimate or dispatch native-priced calls yet.",
                status_code=409,
            )
        adapter = build_provider_adapter_from_connection(settings, connection)
        if adapter is None:
            raise ProviderConnectionAdminError(
                "model_test.provider_unavailable",
                "Supplier is unavailable.",
                status_code=409,
            )
        responses = instance.endpoint_variant == "responses"
        content: Any = payload.prompt
        if image_url:
            content = (
                [
                    {"type": "input_text", "text": payload.prompt},
                    {"type": "input_image", "image_url": image_url},
                ]
                if responses
                else [
                    {"type": "text", "text": payload.prompt},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ]
            )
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
                "input" if responses else "messages": [{"role": "user", "content": content}],
                "params": {"max_tokens": MODEL_TEST_MAX_OUTPUT_TOKENS},
            },
            policy={
                "allow_fallback": False,
                "admin_model_test": True,
                "max_output_tokens": MODEL_TEST_MAX_OUTPUT_TOKENS,
            },
            timeout_ms=60_000,
            context_window=model.context_window,
            price_input=model.price_input,
            price_output=model.price_output,
            price_cache_read=catalog_cache_price(model, "cache_read"),
            price_cache_write=catalog_cache_price(model, "cache_write"),
        )
        budget = ProviderBudgetService()
        run = RunRecord(
            run_id=test_id,
            site_id="admin-model-test",
            ability_name="admin.model-test",
            profile_id="admin.model-test",
            execution_kind=payload.capability,
            policy_json=request.policy,
        )
        claim = budget.claim_before_dispatch(
            session=session,
            run=run,
            provider_id=provider_id,
            model_id=model_id,
            request=request,
        )
        # Keep the dispatched catalog snapshot; commit must not cause a model
        # refresh between the durable reservation and Provider I/O.
        instance_id = instance.instance_id
        session.expunge(model)
        session.commit()
        try:
            result = adapter.execute(request)
        except Exception:
            if claim:
                budget.reconcile(session=session, claim_ids=claim.claim_ids, actual_cost_usd=None)
                session.commit()
            raise
        if claim:
            budget.reconcile(
                session=session, claim_ids=claim.claim_ids, actual_cost_usd=result.budget_cost_usd()
            )
            session.commit()
        output = str(result.output.get("output_text") or result.output.get("text") or "").strip()
        if not output and result.finish_reason != "length":
            raise ProviderExecutionError("model_test.empty_output", "No text was returned.")
        reported_model = result.output.get("reported_model_id")
        reported_model = reported_model.strip()[:191] if isinstance(reported_model, str) else None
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
