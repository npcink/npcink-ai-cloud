from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import literal, select
from starlette.concurrency import run_in_threadpool

from app.adapters.notifications.base import PortalEmailDeliveryError
from app.adapters.notifications.smtp import build_portal_email_sender
from app.adapters.providers.registry import (
    adapter_matches_connection,
    execution_connections_by_provider,
    resolve_live_provider_adapters,
)
from app.adapters.repositories.catalog_repository import (
    CatalogRepository,
    provider_route_identities,
)
from app.adapters.repositories.stats_repository import StatsRepository
from app.api.auth import authorize_internal_request, get_cloud_services
from app.api.commercial_route_support import build_audit_context as _build_audit_context
from app.api.commercial_route_support import get_commercial_service as _get_commercial_service
from app.api.commercial_route_support import service_error_response as _service_error_response
from app.api.envelope import build_envelope
from app.api.routes.admin_model_tests import router as admin_model_tests_router
from app.api.routes.commercial_payments_admin import router as commercial_payments_admin_router
from app.api.routes.commercial_subscriptions_admin import (
    router as commercial_subscriptions_admin_router,
)
from app.api.routes.customer_notifications_admin import (
    router as customer_notifications_admin_router,
)
from app.api.routes.site_compliance_admin import router as site_compliance_admin_router
from app.core.db import get_session
from app.core.logging import get_logger
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
)
from app.core.security import extract_trace_id
from app.domain.advisor.availability import OPERATIONS_ADVISOR_PAUSED
from app.domain.advisor.service import InternalAIAdvisorService
from app.domain.agent_feedback.service import AgentFeedbackService
from app.domain.agent_workflow_metadata import (
    MEDIA_DERIVATIVE_WORKFLOW_ID,
    get_agent_workflow_metadata_projection,
    get_workflow_metadata,
)
from app.domain.audio_generation.contracts import AUDIO_GENERATION_CLOUD_ABILITY
from app.domain.audio_generation.workbench import (
    AudioWorkbenchError,
    AudioWorkbenchService,
)
from app.domain.catalog.pricing import (
    IMAGE_PRICE_CNY,
    TEXT_PRICE_CNY,
    TEXT_PRICE_FIELDS,
    current_text_quote,
    project_image_price_cny,
    project_text_price_cny,
    read_text_price_cny,
)
from app.domain.catalog.service import CatalogPublishConflict, CatalogService
from app.domain.commercial.errors import CommercialServiceError
from app.domain.health.scoring import NO_RECENT_PROVIDER_CALLS_REASON
from app.domain.hosted_model_defaults import (
    DEFAULT_MODEL_TIMEOUT_MS,
    TEXT_AI_PROFILE_ID,
)
from app.domain.image_sources.metrics import ImageSourceMetricsService
from app.domain.media_derivatives.metrics import MediaDerivativeObservabilityService
from app.domain.model_capabilities.contracts import (
    MODEL_CAPABILITIES,
    model_supports_execution_kind,
)
from app.domain.model_capabilities.evidence import (
    capability_evidence_is_current,
    capability_evidence_is_fresh,
    capability_route_fingerprint,
    text_dispatch_fingerprint,
    verified_route_instance_ids,
    verified_routes_by_capability,
)
from app.domain.model_capabilities.probes import (
    CapabilityProbeResult,
    probe_audio_generation,
    probe_embedding,
    probe_image_generation,
    probe_text_model,
    probe_vision,
)
from app.domain.model_references import ModelReferenceError, ModelReferenceService
from app.domain.observability.cli_events import EventDataset, event_page
from app.domain.observability.editor_assist_quality import EditorAssistQualityService
from app.domain.observability.plugin_event_history import get_plugin_event_history
from app.domain.observability.plugin_events import PluginObservabilityService
from app.domain.observability.service import ObservabilityService
from app.domain.provider_connections.model_allowlist import (
    hosted_candidate_catalog_block,
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.service import (
    ProviderConnectionAdminError,
    ProviderConnectionAdminService,
    _image_delivery_probe_verification_inputs,
    record_runtime_image_probe,
    runtime_image_host_repair,
)
from app.domain.provider_resources import build_admin_ai_resource_projection
from app.domain.runtime.availability import paused_runtime_feature
from app.domain.runtime.detail_retention import DETAIL_DAYS
from app.domain.runtime.diagnostics_query import RuntimeDiagnosticsQueryService
from app.domain.runtime.models import (
    RUNTIME_BACKLOG_SCOPE_KIND_PATTERN,
    RUNTIME_DIAGNOSTIC_ISSUE_KIND_PATTERN,
    runtime_int,
)
from app.domain.runtime.provider_budget import (
    DEFAULT_WARNING_RATIO,
)
from app.domain.runtime.run_projection import RuntimeRunProjector
from app.domain.runtime.service import RuntimeRunNotFoundError, RuntimeService
from app.domain.service_settings import (
    ServiceSettingsAdminError,
    ServiceSettingsAdminService,
    resolve_portal_public_base_url,
)
from app.domain.service_settings_values import (
    DEFAULT_SITE_RELINK_COOLDOWN_DAYS,
    MAX_SITE_RELINK_COOLDOWN_DAYS,
    MIN_SITE_RELINK_COOLDOWN_DAYS,
)
from app.domain.site_knowledge.metrics import SiteKnowledgeObservabilityService
from app.domain.site_knowledge.vector_profile import (
    SiteKnowledgeVectorProfileAdminError,
    SiteKnowledgeVectorProfileAdminService,
)
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_PROFILE_ID,
)
from app.domain.usage.rollup import UsageRollupService
from app.domain.wordpress_ai_connector.routing_profiles import (
    ADMIN_PROFILE_REVISION_PREFIX,
    HOSTED_PROFILE_CONTRACT,
    TEXT_MODEL_CONSUMER_PROFILE_IDS,
    TEXT_MODEL_PROFILE_IDS,
    WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
    WP_AI_CONNECTOR_PROFILE_SPECS,
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
    runtime_candidate_source_profile_id,
    wordpress_ai_profile_supports_endpoint,
)
from app.workers.ops_cadence import build_cadence_summary

router = APIRouter(prefix="/internal/service", tags=["service"])
router.include_router(admin_model_tests_router)
router.include_router(site_compliance_admin_router)
router.include_router(commercial_subscriptions_admin_router)
router.include_router(commercial_payments_admin_router)
router.include_router(customer_notifications_admin_router)
logger = get_logger(__name__)
RFC3339_TIMESTAMP_PATTERN = (
    r"(?i)^\d{4}-\d{2}-\d{2}t\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:z|[+-]\d{2}:\d{2})$"
)


def _dict_value(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dict_list(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _build_admin_operational_readiness_projection(
    report: dict[str, object],
) -> dict[str, object]:
    checks = {
        str(check_id): bool(passed)
        for check_id, passed in _dict_value(report.get("checks")).items()
    }
    failed_checks = sorted(check_id for check_id, passed in checks.items() if not passed)
    failure_scopes: list[str] = []
    for scope, prefix in (
        ("dependencies", "dependencies."),
        ("providers", "providers."),
        ("workers", "worker."),
        ("cadence", "cadence."),
    ):
        if any(check_id.startswith(prefix) for check_id in failed_checks):
            failure_scopes.append(scope)

    is_ready = bool(report.get("ok")) and not failed_checks
    return {
        "status": "ok" if is_ready else "error",
        "ok": is_ready,
        "generated_at": str(report.get("generated_at") or ""),
        "checks_total": len(checks),
        "checks_failed": len(failed_checks),
        "failed_checks": failed_checks,
        "failure_scopes": failure_scopes,
        "href": "/admin/troubleshooting",
    }


def _build_admin_overview_operator_projection(
    overview: dict[str, object],
) -> dict[str, object]:
    readiness = _dict_value(overview.get("operational_readiness"))
    runtime = _dict_value(overview.get("runtime_diagnostics"))
    callback = _dict_value(runtime.get("callback"))
    guard = _dict_value(runtime.get("guard"))
    telemetry = _dict_value(overview.get("runtime_telemetry"))
    telemetry_summary = _dict_value(telemetry.get("alert_summary"))
    provider_budget = _dict_value(overview.get("provider_budget"))
    counts = _dict_value(overview.get("counts"))
    expiring = _dict_value(overview.get("expiring_subscriptions"))
    attention_subscriptions = _dict_list(overview.get("attention_subscriptions"))

    readiness_status = str(readiness.get("status") or "").strip().lower()
    if readiness_status == "error":
        resolved_readiness_status = "blocked"
    elif readiness_status == "ok":
        resolved_readiness_status = "ready"
    else:
        resolved_readiness_status = "unknown"

    checks_failed = max(0, runtime_int(readiness.get("checks_failed")))
    raw_failure_scopes = readiness.get("failure_scopes")
    failure_scopes = (
        [str(scope) for scope in raw_failure_scopes]
        if isinstance(raw_failure_scopes, list)
        else []
    )
    readiness_href = str(readiness.get("href") or "/admin/troubleshooting")
    callback_failed = max(0, runtime_int(callback.get("failed")))
    callback_pending = max(0, runtime_int(callback.get("pending")))
    guard_events = max(0, runtime_int(guard.get("recent_events")))
    expiring_in_7_days = max(0, runtime_int(expiring.get("within_7_days")))
    sites_active = max(0, runtime_int(counts.get("sites_active")))
    telemetry_status = str(telemetry_summary.get("status") or "inactive").strip().lower()
    telemetry_alerts = _dict_list(telemetry_summary.get("alerts"))
    first_telemetry_alert = telemetry_alerts[0] if telemetry_alerts else {}
    telemetry_alert_count = max(
        0,
        runtime_int(telemetry_summary.get("alert_count"), default=len(telemetry_alerts)),
    )
    provider_budget_status = str(provider_budget.get("status") or "disabled").strip().lower()
    provider_budget_items = _dict_list(provider_budget.get("items"))
    provider_budget_warning_count = sum(
        1 for item in provider_budget_items if bool(item.get("warning"))
    )

    watch_items: list[tuple[int, dict[str, object]]] = []
    if resolved_readiness_status == "blocked":
        watch_items.append(
            (
                0,
                {
                    "code": "operational_readiness_blocked",
                    "scope": "runtime.operational_readiness",
                    "severity": "action_needed",
                    "value": checks_failed,
                    "detail_code": "operational_readiness_blocked",
                    "detail_args": {"failure_scopes": failure_scopes},
                },
            )
        )
    elif resolved_readiness_status == "unknown":
        watch_items.append(
            (
                0,
                {
                    "code": "operational_readiness_unknown",
                    "scope": "runtime.operational_readiness",
                    "severity": "warn",
                    "value": None,
                    "detail_code": "operational_readiness_unknown",
                    "detail_args": {},
                },
            )
        )

    if callback_failed > 0:
        watch_items.append(
            (
                10,
                {
                    "code": "runtime_callback_failed",
                    "scope": "runtime.callback",
                    "severity": "action_needed",
                    "value": callback_failed,
                    "detail_code": "runtime_callback_failed",
                    "detail_args": {},
                },
            )
        )

    if telemetry_status in {"error", "warning"}:
        telemetry_severity = "action_needed" if telemetry_status == "error" else "warn"
        watch_items.append(
            (
                15 if telemetry_status == "error" else 35,
                {
                    "code": "runtime_telemetry",
                    "scope": "runtime.telemetry_coverage",
                    "severity": telemetry_severity,
                    "value": max(telemetry_alert_count, 1),
                    "detail_code": "runtime_telemetry",
                    "detail_args": {
                        "alert_code": str(first_telemetry_alert.get("code") or ""),
                    },
                },
            )
        )

    if provider_budget_status in {"exceeded", "warning"}:
        watch_items.append(
            (
                12 if provider_budget_status == "exceeded" else 32,
                {
                    "code": "provider_budget_pressure",
                    "scope": "runtime.provider_budget",
                    "severity": "action_needed" if provider_budget_status == "exceeded" else "warn",
                    "value": max(provider_budget_warning_count, 1),
                    "detail_code": "provider_budget_exceeded"
                    if provider_budget_status == "exceeded"
                    else "provider_budget_warning",
                    "detail_args": {},
                },
            )
        )

    if guard_events > 0:
        is_hot = guard_events >= 25
        watch_items.append(
            (
                20 if is_hot else 40,
                {
                    "code": "request_guard_events",
                    "scope": "request.guard",
                    "severity": "action_needed" if is_hot else "warn",
                    "value": guard_events,
                    "detail_code": "request_guard_hot" if is_hot else "request_guard_events",
                    "detail_args": {},
                },
            )
        )

    if attention_subscriptions:
        first_attention = attention_subscriptions[0]
        watch_items.append(
            (
                30,
                {
                    "code": "commercial_subscription_attention",
                    "scope": "commercial.subscription",
                    "severity": "action_needed",
                    "value": len(attention_subscriptions),
                    "detail_code": "commercial_subscription_attention",
                    "detail_args": {
                        "reason": str(
                            first_attention.get("reason")
                            or first_attention.get("message")
                            or ""
                        )
                    },
                },
            )
        )

    if expiring_in_7_days > 0:
        watch_items.append(
            (
                50,
                {
                    "code": "commercial_subscription_expiring",
                    "scope": "commercial.subscription",
                    "severity": "warn",
                    "value": expiring_in_7_days,
                    "detail_code": "commercial_subscription_expiring",
                    "detail_args": {},
                },
            )
        )

    ordered_watch_items = [item for _, item in sorted(watch_items, key=lambda entry: entry[0])]
    if resolved_readiness_status == "blocked":
        status = "error"
        conclusion_code = "operational_readiness_blocked"
    elif resolved_readiness_status == "unknown":
        status = "warning"
        conclusion_code = "operational_readiness_unknown"
    elif callback_failed > 0 or telemetry_status == "error" or provider_budget_status == "exceeded":
        status = "error"
        conclusion_code = (
            "provider_budget_exceeded"
            if provider_budget_status == "exceeded"
            else "runtime_error"
        )
    elif (
        attention_subscriptions
        or telemetry_status == "warning"
        or provider_budget_status == "warning"
        or expiring_in_7_days > 0
        or guard_events > 0
        or callback_pending > 0
    ):
        status = "warning"
        conclusion_code = "warning"
    elif sites_active == 0:
        status = "inactive"
        conclusion_code = "inactive"
    else:
        status = "ok"
        conclusion_code = "ok"

    first_watch_item = ordered_watch_items[0] if ordered_watch_items else {}
    first_watch_scope = str(first_watch_item.get("scope") or "")
    first_watch_code = str(first_watch_item.get("code") or "")
    if resolved_readiness_status in {"blocked", "unknown"}:
        primary_action = {
            "kind": "readiness",
            "href": readiness_href,
        }
    elif first_watch_code == "runtime_telemetry":
        primary_action = {
            "kind": "runtime_telemetry",
            "href": "/admin/troubleshooting",
        }
    elif first_watch_code == "provider_budget_pressure":
        primary_action = {
            "kind": "provider_budget",
            "href": "/admin/ai-resources",
        }
    elif first_watch_scope.startswith(("runtime.", "request.")):
        primary_action = {
            "kind": "accounts",
            "href": "/admin/accounts",
        }
    elif status == "error" or attention_subscriptions or expiring_in_7_days > 0:
        primary_action = {
            "kind": "coverage",
            "href": "/admin/coverage",
        }
    else:
        primary_action = {
            "kind": "accounts",
            "href": "/admin/accounts",
        }

    has_runtime_watch_item = any(
        str(item.get("scope") or "").startswith(("runtime.", "queue.", "request."))
        for item in ordered_watch_items
    )
    return {
        "revision": "admin-overview-operator-projection-v1",
        "status": status,
        "conclusion_code": conclusion_code,
        "conclusion_args": {
            "checks_failed": checks_failed,
            "failure_scopes": failure_scopes,
        },
        "readiness": {
            "status": resolved_readiness_status,
            "checks_failed": checks_failed,
            "failure_scopes": failure_scopes,
            "href": readiness_href,
        },
        "primary_action": primary_action,
        "follow_up_focus": "runtime" if has_runtime_watch_item else "commercial",
        "watch_items": ordered_watch_items,
    }


class AccountPayload(BaseModel):
    account_id: str = ""
    name: str
    primary_email: str = ""
    status: str = "active"
    metadata: dict[str, Any] = Field(default_factory=dict)
    bind_default_free: bool = False


class AccountOperatorProfilePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator_display_name: str = ""
    operator_note: str = ""


class AccountStatusPayload(BaseModel):
    reason: str = ""


class PortalUserDisablePayload(BaseModel):
    reason: str = Field(default="", max_length=500)


class PortalUsersBatchDisablePayload(BaseModel):
    principal_ids: list[str] = Field(default_factory=list)
    reason: str = Field(default="", max_length=500)


class AdminSupportRequestUpdatePayload(BaseModel):
    status: str = ""
    admin_note: str = ""


class AdminSupportRequestMessagePayload(BaseModel):
    body: str = Field(default="", max_length=4000)
    visibility: str = Field(default="public", max_length=32)


class AdminSupportRequestAttachmentPayload(BaseModel):
    filename: str = Field(default="", max_length=191)
    content_type: str = Field(default="", max_length=128)
    content_base64: str = ""
    visibility: str = Field(default="public", max_length=32)
    message_id: str = Field(default="", max_length=191)


class SiteProvisionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site_id: str
    account_id: str
    name: str = ""
    status: str = "provisioning"
    site_url: str | None = Field(default=None, max_length=2048)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SiteStatusPayload(BaseModel):
    reason: str = ""


class SiteRelinkCooldownPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["clear", "set", "reset"]
    cooldown_until: datetime | None = None
    reason: str = Field(default="", max_length=500)


class AccountMemberAccessPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    status: str = "active"
    site_id: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class SiteKeyPayload(BaseModel):
    key_id: str | None = None
    secret: str | None = None
    scopes: list[str] = Field(default_factory=list)
    label: str = ""
    expires_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class KeyExpirePayload(BaseModel):
    expires_at: datetime


class PlanPayload(BaseModel):
    plan_id: str
    name: str
    status: str = "active"
    description: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class PlanVersionPayload(BaseModel):
    plan_version_id: str
    version_label: str
    status: str = "published"
    currency: str = "CNY"
    entitlements: dict[str, Any] = Field(default_factory=dict)
    budgets: dict[str, Any] = Field(default_factory=dict)
    concurrency: dict[str, Any] = Field(default_factory=dict)
    policy: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    sales_price_cny: float | None = Field(default=None, ge=0)


class AdminPlanParametersPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(min_length=1, max_length=128)

    monthly_included_points: float = Field(ge=0)
    site_limit: int = Field(ge=1)
    max_vector_documents: int = Field(ge=0)
    max_media_images: int = Field(ge=0)
    max_cost_cny_per_period: float = Field(ge=0)
    sales_price_cny: float = Field(ge=0)
    max_active_runs: int = Field(ge=0)
    max_batch_items: int = Field(ge=0)
    grace_period_days: int = Field(ge=0)


class SubscriptionPayload(BaseModel):
    subscription_id: str | None = None
    account_id: str
    plan_id: str
    plan_version_id: str
    status: str = "active"
    current_period_start_at: datetime | None = None
    current_period_end_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SubscriptionTopUpPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_period_start_at: datetime | None = None
    target_period_end_at: datetime | None = None
    ai_credits_increment: float = 0.0
    runs_increment: float = 0.0
    tokens_increment: float = 0.0
    cost_cny_increment: float = 0.0
    reason: str = ""
    note: str = ""


class AccountCreditAdjustmentPayload(BaseModel):
    event_type: str = "adjustment"
    ai_credit_delta: float
    reason: str = ""
    note: str = ""


class PaymentOrderPayload(BaseModel):
    account_id: str
    plan_id: str
    plan_version_id: str
    amount: float
    currency: str = "CNY"
    provider: str = "alipay"
    subject: str = ""
    site_id: str = ""
    refund_window_days: int = 14
    metadata: dict[str, Any] = Field(default_factory=dict)


class CreditPackPaymentOrderPayload(BaseModel):
    account_id: str
    pack_id: str
    provider: str = "alipay"
    site_id: str = ""


class AgencyQuotePayload(BaseModel):
    amount_cny: float = Field(gt=0, le=9_999_999_999.99)
    valid_days: int = Field(default=7, ge=1, le=30)
    trial_enabled: bool = True
    trial_ai_credit_limit: int = Field(default=20_000, ge=0, le=20_000)


class AgencyTrialApprovalPayload(BaseModel):
    principal_id: str = Field(default="", max_length=191)
    site_domain: str = Field(default="", max_length=255)
    trial_ai_credit_limit: int = Field(default=20_000, ge=0, le=20_000)


class CreditPackCatalogItemPayload(BaseModel):
    pack_id: str
    label: str = ""
    ai_credits: int = 0
    amount: float = 0.0
    currency: str = "CNY"
    recommended_for_tiers: list[str] = Field(default_factory=list)
    validity_days: int = 365
    active: bool = True


class CreditPackCatalogPayload(BaseModel):
    expected_revision: str | None = Field(default=None, max_length=128)
    items: list[CreditPackCatalogItemPayload] = Field(default_factory=list)


class PaymentSucceededPayload(BaseModel):
    provider_trade_no: str = ""
    provider_event_id: str = ""
    paid_at: datetime | None = None
    amount: float | None = None
    raw_event: dict[str, Any] = Field(default_factory=dict)


class PaymentRefundPayload(BaseModel):
    amount: float | None = None
    reason: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class PaymentRefundSucceededPayload(BaseModel):
    provider_refund_no: str = ""
    provider_event_id: str = ""
    succeeded_at: datetime | None = None
    raw_event: dict[str, Any] = Field(default_factory=dict)


class PluginAttentionStatePayload(BaseModel):
    attention_key: str = Field(min_length=16, max_length=128)
    attention_code: str = Field(default="", max_length=128)
    action: str = Field(default="acknowledge", max_length=32)
    site_id: str = Field(default="", max_length=191)
    plugin_slug: str = Field(default="", max_length=64)
    event_kind: str = Field(default="", max_length=96)
    error_code: str = Field(default="", max_length=128)
    mute_hours: int = Field(default=24, ge=1, le=720)
    note: str = Field(default="", max_length=512)


class AudioWorkbenchCreatePayload(BaseModel):
    intent: str = Field(default="article_narration", max_length=64)
    site_id: str = Field(default="", max_length=191)
    title: str = Field(default="", max_length=240)
    body: str = Field(min_length=1, max_length=25000)
    format: str = Field(default="mp3", max_length=16)
    preview_instance_id: str = Field(default="", max_length=191)


class ProviderConnectionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str | None = Field(default=None, max_length=64)
    provider_id: str | None = Field(default=None, max_length=64)
    provider_type: str | None = Field(default=None, max_length=64)
    kind: str | None = Field(default=None, max_length=64)
    display_name: str = Field(default="", max_length=191)
    enabled: bool = True
    base_url: str = Field(default="", max_length=500)
    source_role: str = Field(default="execution_source", max_length=32)
    capability_ids: list[str] = Field(default_factory=list)
    runtime_profile_ids: list[str] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    credential: str | None = None
    secret: str | None = None
    secretless: bool | None = None
    confirm_interrupted_profile_ids: list[str] = Field(default_factory=list, max_length=8)


class ProviderPriceTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(min_length=1, max_length=191)
    instance_id: str = Field(min_length=1, max_length=191)
    endpoint_variant: str = Field(min_length=1, max_length=64)
    expected_connection_updated_at: str = Field(min_length=1, max_length=64)
    expected_model_revision: str = Field(min_length=1, max_length=64)
    unit: str = Field(min_length=1, max_length=32)


class ProviderImagePricePayload(ProviderPriceTarget):
    price_per_image: float = Field(strict=True)


class ProviderTextPricePayload(ProviderPriceTarget):
    price_input: float = Field(strict=True)
    price_output: float = Field(strict=True)
    price_cache_read: float | None = Field(default=None, strict=True)
    price_cache_write: float | None = Field(default=None, strict=True)


class ProviderConnectionDeletePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_updated_at: datetime


class ProviderImageHostApprovalPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_run_id: str = Field(default="", max_length=191)
    evidence_probe_id: str = Field(default="", max_length=191)


class SiteKnowledgeVectorProfilePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential: str | None = Field(default=None, max_length=500)


class SiteKnowledgeVectorStorePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint: str | None = Field(default=None, max_length=500)
    token: str | None = Field(default=None, max_length=1000)


class SiteKnowledgeIndexRebuildPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation: Literal["rebuild_site_knowledge_index"]


class PortalPublicServiceSettingsPayload(BaseModel):
    enabled: bool = True
    public_base_url: str = Field(max_length=500)


class PortalRegistrationServiceSettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    public_registration_enabled: bool
    email_allowlist: list[str] = Field(max_length=200)


class QQLoginServiceSettingsPayload(BaseModel):
    enabled: bool = True
    client_id: str = Field(max_length=191)
    client_secret: str | None = Field(default=None, max_length=500)
    redirect_uri: str = Field(default="", max_length=500)
    scope: str = Field(default="get_user_info", max_length=128)
    timeout_seconds: float = Field(default=10.0, gt=0, le=60)


class PortalEmailServiceSettingsPayload(BaseModel):
    enabled: bool = True
    smtp_host: str = Field(max_length=191)
    smtp_port: int = Field(default=465, gt=0, le=65535)
    smtp_username: str = Field(default="", max_length=191)
    smtp_password: str | None = Field(default=None, max_length=500)
    smtp_use_ssl: bool = True
    smtp_use_starttls: bool = False
    smtp_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    from_email: str = Field(max_length=320)
    from_name: str = Field(default="", max_length=191)
    reply_to: str = Field(default="", max_length=320)


class AlipayPaymentServiceSettingsPayload(BaseModel):
    enabled: bool = True
    app_id: str = Field(default="", max_length=191)
    notify_url: str = Field(default="", max_length=500)
    return_url: str = Field(default="", max_length=500)
    private_key: str | None = Field(default=None, max_length=20000)
    public_key: str | None = Field(default=None, max_length=20000)


class SiteRelinkPolicyServiceSettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    cooldown_days: int = Field(
        default=DEFAULT_SITE_RELINK_COOLDOWN_DAYS,
        ge=MIN_SITE_RELINK_COOLDOWN_DAYS, le=MAX_SITE_RELINK_COOLDOWN_DAYS,
    )


class MediaRecognitionPolicyServiceSettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    window_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    window_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    daily_limit: int | None = Field(default=None, ge=1, le=10000)


class PlatformPreferencesServiceSettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(min_length=1, max_length=64)


class ProviderBudgetProviderPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1, max_length=64)
    unit: Literal["CNY"] = "CNY"
    daily_cny: float = Field(strict=True)
    monthly_cny: float = Field(strict=True)


class ProviderAccountSpendBudgetPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: str | None = Field(max_length=64)
    warning_ratio: float = Field(default=DEFAULT_WARNING_RATIO, ge=0.01, le=1, strict=True)
    providers: list[ProviderBudgetProviderPayload] = Field(min_length=1)


class ServiceSettingsEmailTestPayload(BaseModel):
    recipient_email: str = Field(min_length=3, max_length=320)


class ServiceSettingsEmailPreviewPayload(BaseModel):
    preview_type: str = Field(default="login", max_length=32)
    locale: str = Field(default="zh-CN", max_length=16)
    from_name: str = Field(default="", max_length=191)
    from_email: str = Field(default="", max_length=320)


class ModelReferenceSyncPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: dict[str, Any] | None = None


class HostedRuntimeProfilePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(max_length=64)
    candidate_instance_ids: list[str] = Field(default_factory=list)
    timeout_ms: int = Field(default=DEFAULT_MODEL_TIMEOUT_MS, ge=1000, le=120000)
    allow_fallback: bool = True
    max_retries: int = Field(default=0, ge=0, le=1)
    note: str = Field(default="", max_length=512)

    @field_validator("candidate_instance_ids")
    @classmethod
    def normalize_candidates(cls, values: list[str]) -> list[str]:
        # Keep duplicates for the explicit validation error; order defines the slots.
        return [value.strip() for value in values if value.strip()]


class HostedRuntimeProfileSettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["cloud-hosted-runtime-profiles.v1"]
    platform_kind: Literal["wordpress"]
    connector_id: Literal["wordpress_ai_connector"]
    operation_contract_version: Literal["wordpress_operation.v1"]
    profiles: list[HostedRuntimeProfilePayload]


class HostedRuntimeCapabilityProbePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability: Literal["text", "vision", "embedding", "image_generation", "audio_generation"]
    instance_id: str = Field(min_length=1, max_length=191)
    timeout_ms: int = Field(default=30000, ge=1000, le=120000)


class OpsSummaryDisclosureReviewPayload(BaseModel):
    cache_key: str = Field(min_length=16, max_length=128)
    review_status: str = Field(max_length=32)
    actor_ref: str = Field(
        default="internal",
        max_length=191,
        deprecated=True,
        description="Deprecated and ignored; reviewer identity comes from trusted auth context.",
    )
    note: str = Field(default="", max_length=512)


def _get_catalog_service(request: Request) -> CatalogService:
    services = get_cloud_services(request)
    return CatalogService(
        services.settings.database_url,
        providers=resolve_live_provider_adapters(
            services.settings,
            base_providers=services.providers,
            include_enabled_connections=True,
        ),
    )


def _get_advisor_service(request: Request) -> InternalAIAdvisorService:
    services = get_cloud_services(request)
    return InternalAIAdvisorService(
        services.settings.database_url,
        providers=services.providers,
        allowed_summarizer_provider_ids=_csv_set(
            services.settings.internal_ops_summarizer_provider_allowlist
        ),
    )


def _csv_set(value: str) -> set[str]:
    return {item.strip() for item in str(value or "").split(",") if item.strip()}


def _advisor_range_to_hours(value: str) -> int:
    normalized = str(value or "").strip().lower()
    if normalized.endswith("h"):
        try:
            return min(168, max(1, int(normalized[:-1])))
        except ValueError:
            return 24
    if normalized.endswith("d"):
        try:
            return min(168, max(1, int(normalized[:-1]) * 24))
        except ValueError:
            return 24
    return 24


def _build_audit_payload(payload: BaseModel | None = None) -> dict[str, Any]:
    if payload is None:
        return {}
    return payload.model_dump(mode="json")


def _send_support_request_update_notification(
    request: Request,
    *,
    result: dict[str, object],
) -> dict[str, object]:
    request_payload = result.get("request") if isinstance(result.get("request"), dict) else {}
    message_payload = result.get("message") if isinstance(result.get("message"), dict) else {}
    if not isinstance(request_payload, dict) or not isinstance(message_payload, dict):
        return {"attempted": False, "delivered": False, "reason": "invalid_payload"}
    if str(message_payload.get("visibility") or "") != "public":
        return {"attempted": False, "delivered": False, "reason": "internal_message"}
    recipient_email = str(request_payload.get("email") or "").strip()
    if not recipient_email:
        return {"attempted": False, "delivered": False, "reason": "missing_recipient"}
    services = get_cloud_services(request)
    email_sender = services.portal_email_sender or build_portal_email_sender(
        services.settings,
        database_url=services.settings.database_url,
    )
    if email_sender is None:
        return {"attempted": False, "delivered": False, "reason": "email_not_configured"}
    try:
        portal_base_url = resolve_portal_public_base_url(
            services.settings.database_url,
            services.settings,
        ).rstrip("/")
        email_sender.send_support_request_update(
            recipient_email=recipient_email,
            request_id=str(request_payload.get("request_id") or ""),
            title=str(request_payload.get("title") or ""),
            status=str(request_payload.get("status") or ""),
            message_body=str(message_payload.get("body") or ""),
            project_name=services.settings.project_name,
            portal_url=(
                f"{portal_base_url}/portal/support/{request_payload.get('request_id') or ''}"
            ),
            locale=str(request.headers.get("accept-language") or "zh-CN"),
        )
    except (NotImplementedError, AttributeError):
        return {"attempted": False, "delivered": False, "reason": "sender_not_supported"}
    except PortalEmailDeliveryError:
        logger.exception(
            "support request update email delivery failed: request_id=%s trace_id=%s",
            str(request_payload.get("request_id") or ""),
            extract_trace_id(request.headers.get("traceparent", "")),
        )
        return {
            "attempted": True,
            "delivered": False,
            "reason": "delivery_failed",
        }
    return {"attempted": True, "delivered": True, "reason": ""}


def _record_provider_connection_audit(
    request: Request,
    *,
    event_kind: str,
    outcome: str,
    scope_id: str,
    request_payload: ProviderConnectionPayload | None = None,
    result: dict[str, Any] | None = None,
    error_code: str = "",
    message: str = "",
) -> dict[str, Any] | None:
    try:
        return _get_commercial_service(request).record_service_audit_event(
            audit_context=_build_audit_context(request),
            event_kind=event_kind,
            outcome=outcome,
            scope_kind="provider_connection",
            scope_id=scope_id,
            payload_json=_provider_connection_audit_payload(
                request_payload=request_payload,
                result=result,
                error_code=error_code,
                message=message,
            ),
        )
    except Exception:
        return None


def _record_site_knowledge_vector_profile_audit(
    request: Request,
    *,
    event_kind: str = "site_knowledge_vector_profile.save_and_verify",
    outcome: str,
    credential_present: bool,
    result: dict[str, Any] | None = None,
    error_code: str = "",
    message: str = "",
) -> dict[str, Any] | None:
    try:
        return _get_commercial_service(request).record_service_audit_event(
            audit_context=_build_audit_context(request),
            event_kind=event_kind,
            outcome=outcome,
            scope_kind="runtime_profile",
            scope_id=SITE_KNOWLEDGE_VECTOR_PROFILE_ID,
            payload_json={
                "surface": "admin_site_knowledge_vector_profile",
                "credential_present": credential_present,
                "credential_value_exposure": "none",
                "status": str((result or {}).get("status") or ""),
                "provider_id": str(
                    (result or {}).get("vector_store", {}).get("provider_id")
                    or (result or {}).get("provider", {}).get("provider_id")
                    or ""
                ),
                "model_id": str((result or {}).get("model_id") or ""),
                "dimensions": int((result or {}).get("dimensions") or 0),
                "error_code": error_code,
                "message": message,
                "content_exposed": False,
                "direct_wordpress_write": False,
            },
        )
    except Exception:
        return None


def _record_capability_probe_audit(
    request: Request,
    *,
    instance_id: str,
    capability: str,
    state: str,
    route_fingerprint: str,
    error_code: str = "",
) -> dict[str, Any] | None:
    """Record probe outcome metadata without retaining provider payloads."""

    try:
        return _get_commercial_service(request).record_service_audit_event(
            audit_context=_build_audit_context(request),
            event_kind="runtime_profile.capability_probe",
            outcome="succeeded" if state == "verified" else "failed",
            scope_kind="runtime_profile",
            scope_id=instance_id,
            payload_json={
                "capability": capability,
                "state": state,
                "route_fingerprint": route_fingerprint,
                "error_code": error_code,
                "provider_payload_retained": False,
            },
        )
    except Exception:
        return None


def _record_service_setting_audit(
    request: Request,
    *,
    event_kind: str,
    outcome: str,
    setting_id: str,
    result: dict[str, Any] | None = None,
    error_code: str = "",
    message: str = "",
) -> None:
    try:
        _get_commercial_service(request).record_service_audit_event(
            audit_context=_build_audit_context(request),
            event_kind=event_kind,
            outcome=outcome,
            scope_kind="service_setting",
            scope_id=setting_id,
            payload_json={
                "surface": "admin_service_settings",
                "setting_id": setting_id,
                "result": _service_setting_audit_result(result or {}),
                "error_code": error_code,
                "message": message,
                "credential_value_exposure": "none",
            },
        )
    except Exception:
        return


def _service_setting_audit_result(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "setting_id": str(result.get("setting_id") or ""),
        "enabled": bool(result.get("enabled")),
        "configured": bool(result.get("configured")),
        "status": str(result.get("status") or ""),
        "last_error_code": str(result.get("last_error_code") or ""),
    }


def _provider_connection_audit_payload(
    *,
    request_payload: ProviderConnectionPayload | None,
    result: dict[str, Any] | None,
    error_code: str,
    message: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "surface": "admin_provider_connections",
        "credential_value_exposure": "presence_only",
        "content_exposed": False,
    }
    if request_payload is not None:
        raw = request_payload.model_dump(mode="json")
        payload["request"] = {
            "connection_id": str(raw.get("connection_id") or ""),
            "provider_id": str(raw.get("provider_id") or ""),
            "provider_type": str(raw.get("provider_type") or ""),
            "kind": str(raw.get("kind") or ""),
            "enabled": bool(raw.get("enabled", True)),
            "base_url_present": bool(str(raw.get("base_url") or "").strip()),
            "capability_ids": [str(item) for item in raw.get("capability_ids", []) if str(item)],
            "runtime_profile_ids": [
                str(item) for item in raw.get("runtime_profile_ids", []) if str(item)
            ],
            "credential_provided": bool(str(raw.get("credential") or "").strip()),
            "secret_provided": bool(str(raw.get("secret") or "").strip()),
            "config_present": bool(raw.get("config")),
            "metadata_present": bool(raw.get("metadata")),
            "confirmed_interrupted_profile_ids": [
                profile_id for profile_id in raw.get("confirm_interrupted_profile_ids", [])
                if profile_id in WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID
            ],
        }
    if result:
        payload["result"] = _provider_connection_result_summary(result)
    if error_code:
        payload["error_code"] = error_code
    if message:
        payload["message"] = message[:360]
    return payload


def _provider_connection_result_summary(result: dict[str, Any]) -> dict[str, Any]:
    connection = _dict_value(result.get("connection"))
    if not connection and str(result.get("connection_id") or ""):
        connection = result
    summary: dict[str, Any] = {}
    if result.get("approved_image_output_host"):
        summary["approved_image_output_host"] = str(result.get("approved_image_output_host") or "")
        summary["evidence_run_id"] = str(result.get("evidence_run_id") or "")
    if connection:
        summary["connection"] = {
            "connection_id": str(connection.get("connection_id") or ""),
            "provider_id": str(connection.get("provider_id") or ""),
            "provider_type": str(connection.get("provider_type") or ""),
            "kind": str(connection.get("kind") or ""),
            "enabled": bool(connection.get("enabled")),
            "configured": bool(connection.get("configured")),
            "status": str(connection.get("status") or ""),
            "capability_ids": [
                str(item) for item in connection.get("capability_ids", []) if str(item)
            ],
            "runtime_profile_ids": [
                str(item) for item in connection.get("runtime_profile_ids", []) if str(item)
            ],
        }
    if "imported" in result or "skipped" in result:
        summary["imported_connection_ids"] = [
            str(_dict_value(item).get("connection_id") or "")
            for item in result.get("imported", [])
            if isinstance(item, dict)
        ]
        summary["skipped"] = [
            {
                "connection_id": str(_dict_value(item).get("connection_id") or ""),
                "reason": str(_dict_value(item).get("reason") or ""),
            }
            for item in result.get("skipped", [])
            if isinstance(item, dict)
        ]
    if "deleted" in result:
        summary["deleted"] = bool(result.get("deleted"))
    if "ok" in result:
        summary["test"] = {
            "ok": bool(result.get("ok")),
            "status": str(result.get("status") or ""),
            "stage": str(result.get("stage") or ""),
            "error_code": str(result.get("error_code") or ""),
            "catalog_model_count": int(_dict_value(result.get("catalog")).get("model_count") or 0),
        }
    return summary


def _build_audit_filters(
    *,
    account_id: str | None = None,
    site_id: str | None = None,
    event_kind: str | None = None,
    outcome: str | None = None,
    idempotency_key: str | None = None,
    scope_kind: str | None = None,
    scope_id: str | None = None,
) -> dict[str, str]:
    filters: dict[str, str] = {}
    if account_id:
        filters["account_id"] = str(account_id)
    if site_id:
        filters["site_id"] = str(site_id)
    if event_kind:
        filters["event_kind"] = str(event_kind)
    if outcome:
        filters["outcome"] = str(outcome)
    if idempotency_key:
        filters["idempotency_key"] = str(idempotency_key)
    if scope_kind:
        filters["scope_kind"] = str(scope_kind)
    if scope_id:
        filters["scope_id"] = str(scope_id)
    return filters


def _parse_audit_rfc3339_filter(value: str | None) -> datetime | None:
    if value is None:
        return None
    if re.fullmatch(RFC3339_TIMESTAMP_PATTERN, value) is None:
        raise ValueError("audit time filter is not RFC3339")
    normalized_value = f"{value[:-1]}+00:00" if value.lower().endswith("z") else value
    parsed = datetime.fromisoformat(normalized_value)
    if parsed.tzinfo is None:
        raise ValueError("audit time filter timezone is required")
    return parsed


def _build_operator_receipt(
    *,
    event_kind: str,
    scope_kind: str,
    scope_id: str,
    outcome: str,
    effective_summary: str,
    audit_event: dict[str, Any] | None = None,
    audit_state: Literal["persisted", "unavailable", "not_applicable"],
    account_id: str | None = None,
    site_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    resolved_account_id = str((audit_event or {}).get("account_id") or account_id or "").strip()
    resolved_site_id = str((audit_event or {}).get("site_id") or site_id or "").strip()
    resolved_idempotency_key = str(
        (audit_event or {}).get("idempotency_key") or idempotency_key or ""
    ).strip()
    receipt: dict[str, Any] = {
        "event_kind": event_kind,
        "scope_kind": scope_kind,
        "scope_id": scope_id,
        "outcome": outcome,
        "effective_summary": effective_summary,
        "audit_state": audit_state,
        "audit_filters": _build_audit_filters(
            account_id=resolved_account_id,
            site_id=resolved_site_id,
            event_kind=event_kind,
            outcome=outcome,
            idempotency_key=resolved_idempotency_key,
            scope_kind=scope_kind,
            scope_id=scope_id,
        ),
    }
    audit_event_id = int((audit_event or {}).get("event_id") or 0)
    if audit_event_id > 0:
        receipt["audit_event_id"] = audit_event_id
    return receipt


def _merge_receipt(data: Any, receipt: dict[str, Any]) -> Any:
    if isinstance(data, dict):
        return {**data, "receipt": receipt}
    return {"value": data, "receipt": receipt}


def _serialize_hosted_runtime_instance(
    instance: Any,
    model: Any,
    provider: Any | None = None,
    capability_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    model_metadata = model.raw_json if isinstance(model.raw_json, dict) else {}
    serialized_capability_evidence = {
        capability: {
            "state": str(item.state or ""),
            "source": str(item.source or ""),
            "revision": str(item.revision or ""),
            "checked_at": item.checked_at.isoformat() if item.checked_at else "",
            "error_code": str(item.error_code or ""),
        }
        for capability, item in (capability_evidence or {}).items()
        if item is not None
    }
    return {
        "instance_id": str(instance.instance_id or ""),
        "provider_id": str(instance.provider_id or ""),
        "provider_display_name": str(getattr(provider, "display_name", "") or ""),
        "adapter_type": str(getattr(provider, "adapter_type", "") or ""),
        "model_id": str(instance.model_id or ""),
        "endpoint_variant": str(instance.endpoint_variant or ""),
        "region": str(instance.region or ""),
        "health_status": str(instance.health_status or "unknown"),
        "weight": int(instance.weight or 0),
        "capability_tags": list(instance.capability_tags or []),
        "model_status": str(model.status or ""),
        "model_feature": str(model.feature or ""),
        "upstream_model_id": str(
            model_metadata.get("upstream_model_id") or instance.model_id or ""
        ),
        "catalog_source": str(model_metadata.get("catalog_source") or ""),
        "upstream_status": str(model_metadata.get("upstream_status") or "current"),
        TEXT_PRICE_CNY: project_text_price_cny(model),
        IMAGE_PRICE_CNY: project_image_price_cny(model, endpoint_variant=instance.endpoint_variant),
        "vision_evidence": serialized_capability_evidence.get("vision"),
        "capability_evidence": serialized_capability_evidence,
    }


def _hosted_runtime_instance_is_routing_eligible(
    instance: Any,
    model: Any | None,
) -> bool:
    return bool(
        model is not None
        and str(model.status or "") == "available"
        and not bool(model.is_deprecated)
        and str(instance.health_status or "unknown") != "unhealthy"
    )


def _hosted_runtime_model_diagnostic(
    *, instance_id: str, provider_id: str, model_id: str, reason: str,
    providers_by_id: dict[str, Any],
) -> dict[str, str]:
    provider = providers_by_id.get(provider_id)
    return {
        "instance_id": instance_id,
        "provider_id": provider_id,
        "provider_display_name": str(provider.display_name) if provider else provider_id,
        "model_id": model_id,
        "reason": reason,
    }


def _build_hosted_runtime_profile_projection(database_url: str) -> dict[str, Any]:
    evidence_now = datetime.now(UTC)
    with get_session(database_url) as session:
        repository = CatalogRepository(session)
        connections = repository.list_enabled_provider_connections()
        provider_model_allowlist = provider_model_allowlist_from_connections(connections)
        route_identities = provider_route_identities(connections)
        image_host_repairs = {
            repair["instance_id"]: (connection, repair)
            for connection in connections
            if (repair := runtime_image_host_repair(connection)) is not None
        }
        instances = repository.list_instances_for_provider()
        models_by_id = repository.models_by_id({row.model_id for row in instances})
        providers_by_id = repository.providers_by_id(
            {item.provider_id for item in instances}
            | set(provider_model_allowlist.allowed_model_ids_by_provider)
        )
        sources = execution_connections_by_provider(connections)
        instance_counts = Counter(row.model_id for row in instances)
        instances_by_id = {instance.instance_id: instance for instance in instances}
        latest_evidence = repository.latest_capability_evidence(
            instances_by_id.keys(), MODEL_CAPABILITIES,
        )

        available_instances_by_kind: dict[str, list[dict[str, Any]]] = {
            "text": [],
            "vision": [],
            "image_generation": [],
            "audio_generation": [],
        }
        unavailable_models: list[dict[str, str]] = []
        blocks_by_id: dict[str, dict[str, str]] = {}
        synced_model_keys = {(item.provider_id, item.model_id) for item in instances}
        for provider_id, enabled_ids in sorted(
            provider_model_allowlist.allowed_model_ids_by_provider.items()
        ):
            for model_id in sorted(enabled_ids):
                if (provider_id, model_id) not in synced_model_keys:
                    unavailable_models.append(_hosted_runtime_model_diagnostic(
                        instance_id="", provider_id=provider_id, model_id=model_id,
                        reason="not_in_runtime_catalog", providers_by_id=providers_by_id,
                    ))
        for instance in instances:
            model = models_by_id.get(instance.model_id)
            reason = hosted_candidate_catalog_block(instance, model, provider_model_allowlist)
            if reason:
                block = _hosted_runtime_model_diagnostic(
                    instance_id=instance.instance_id, provider_id=instance.provider_id,
                    model_id=instance.model_id, reason=reason, providers_by_id=providers_by_id,
                )
                unavailable_models.append(block)
                blocks_by_id[instance.instance_id] = block
                continue
            assert model is not None
            if model.feature not in available_instances_by_kind:
                continue
            # A recent failure belongs in diagnostics, not in the usable candidate list.
            fresh_evidence = {}
            by_capability = latest_evidence.get(instance.instance_id, {})
            for capability in MODEL_CAPABILITIES:
                evidence = by_capability.get(capability)
                if evidence is None:
                    continue
                fingerprint = capability_route_fingerprint(
                    capability=capability, instance=instance, route_identities=route_identities,
                )
                if fingerprint and capability_evidence_is_fresh(
                    evidence, route_fingerprint=fingerprint, now=evidence_now,
                ):
                    fresh_evidence[capability] = evidence
            projected_instance = _serialize_hosted_runtime_instance(
                instance, model, providers_by_id.get(instance.provider_id),
                capability_evidence=fresh_evidence,
            )
            # Reuse this Admin read for the existing version-checked price PUT.
            owners = sources.get(instance.provider_id, [])
            if (
                model_supports_execution_kind(model.feature, "text")
                and instance.endpoint_variant == "responses"
                and len(owners) == 1 and instance_counts[instance.model_id] == 1
            ):
                route = route_identities.get(instance.provider_id)
                price_binding = text_dispatch_fingerprint(instance, route) if route else None
                quote = read_text_price_cny(model.raw_json)
                if quote is not None and not current_text_quote(
                    quote, model.revision, price_binding or "",
                ):
                    # No old price defaults on a new supplier endpoint, even for zero rates.
                    projected_instance[TEXT_PRICE_CNY] = {
                        **(project_text_price_cny(None) or {}), "status": "invalid",
                    }
                projected_instance.update(
                    connection_id=owners[0].connection_id,
                    expected_connection_updated_at=owners[0].updated_at.isoformat(),
                    expected_model_revision=model.revision,
                )
            repair_entry = image_host_repairs.get(instance.instance_id)
            if model.feature == "image_generation" and repair_entry:
                connection, repair = repair_entry
                config = connection.config_json or {}
                repair_provider_id = str(config.get("provider_id") or connection.connection_id)
                if repair_provider_id == instance.provider_id:
                    projected_instance["image_host_repair"] = repair
            available_instances_by_kind[model.feature].append(projected_instance)

        # The execution health score deliberately treats no samples as eligible.
        # Surface that evidence separately without changing routing or release readiness.
        text_capable_instances = [
            *available_instances_by_kind["text"], *available_instances_by_kind["vision"],
        ]
        unobserved_ids = {
            snapshot.instance_id
            for snapshot in StatsRepository(session).list_latest_health_snapshots(
                [item["instance_id"] for item in text_capable_instances]
            )
            if snapshot.reason == NO_RECENT_PROVIDER_CALLS_REASON
        }
        for item in text_capable_instances:
            if item["instance_id"] in unobserved_ids:
                item["health_observation"] = "no_recent_calls"

        profiles: list[dict[str, Any]] = []
        profile_ids = set(WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID)
        profiles_by_id = repository.profiles_by_id(profile_ids)
        bindings = repository.bindings_by_id(profile_ids)
        slots_by_source = {
            key: list(row.candidate_instance_ids or [])[:2] for key, row in bindings.items()
        }
        text_slots = slots_by_source.get(WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID, [])
        proofs = verified_routes_by_capability(
            repository,
            instances=[instances_by_id[key] for key in text_slots if key in instances_by_id],
            capabilities=("text", "vision"),
            route_identities=route_identities,
            now=evidence_now,
        )
        for spec in WP_AI_CONNECTOR_PROFILE_SPECS:
            profile = profiles_by_id.get(spec.profile_id)
            own_binding = bindings.get(spec.profile_id)
            uses_text_model = spec.profile_id in TEXT_MODEL_PROFILE_IDS
            source_id = runtime_candidate_source_profile_id(spec.profile_id)
            binding = bindings.get(source_id)
            policy = profile.default_policy_json if profile is not None else {}
            if not isinstance(policy, dict):
                policy = {}
            selection_policy = own_binding.selection_policy_json if own_binding is not None else {}
            if not isinstance(selection_policy, dict):
                selection_policy = {}
            note = str(policy.get("operator_note", selection_policy.get("operator_note", "")))
            candidate_instance_ids = slots_by_source.get(source_id, [])
            effective_candidate_instance_ids: list[str] = []
            blocked_candidates: list[dict[str, str]] = []
            for instance_id in candidate_instance_ids:
                saved_instance = instances_by_id.get(instance_id)
                saved_block = blocks_by_id.get(instance_id)
                if saved_block is not None:
                    blocked_candidates.append(saved_block)
                    continue
                reason = ""
                if saved_instance is None:
                    reason = "not_in_runtime_catalog"
                elif not wordpress_ai_profile_supports_endpoint(
                    spec.profile_id, saved_instance.endpoint_variant
                ) or not model_supports_execution_kind(
                    models_by_id[saved_instance.model_id].feature, spec.execution_kind
                ):
                    reason = "incompatible_use"
                elif uses_text_model and (
                    instance_id not in proofs["text"]
                    or instance_id not in proofs[spec.execution_kind]
                ):
                    reason = "capability_unverified"
                if reason:
                    blocked_candidates.append(_hosted_runtime_model_diagnostic(
                        instance_id=instance_id,
                        provider_id=saved_instance.provider_id if saved_instance else "",
                        model_id=saved_instance.model_id if saved_instance else "", reason=reason,
                        providers_by_id=providers_by_id,
                    ))
                    continue
                effective_candidate_instance_ids.append(instance_id)

            # Keep this exact profile and saved binding separate from provider-wide
            # health, admin probes, and runs from older configurations.
            latest_run = None
            if binding is not None and candidate_instance_ids:
                started_since_binding = RunRecord.started_at >= binding.updated_at
                if (
                    session.get_bind().dialect.name == "sqlite"
                    and not binding.updated_at.microsecond
                ):
                    # SQLite's server default omits fractional seconds; an ORM datetime bind
                    # adds .000000 and would sort an equal whole-second run before the cutoff.
                    started_since_binding = RunRecord.started_at >= literal(
                        binding.updated_at.isoformat(sep=" ", timespec="seconds"),
                    )
                run = session.execute(select(
                    RunRecord.run_id, RunRecord.site_id, RunRecord.status, RunRecord.finished_at,
                ).where(
                    RunRecord.profile_id == spec.profile_id,
                    started_since_binding,
                    RunRecord.started_at >= evidence_now - timedelta(days=14),
                    RunRecord.finished_at.is_not(None),
                    RunRecord.status.in_(("succeeded", "failed", "canceled")),
                ).order_by(RunRecord.finished_at.desc(), RunRecord.run_id.desc()).limit(1)
                ).one_or_none()
                if run:
                    # A planned or early-failed run can have a selected model without
                    # making any supplier request. Only call evidence proves a model ran.
                    call = session.execute(select(
                        ProviderCallRecord.model_id, ProviderCallRecord.instance_id,
                        ProviderCallRecord.fallback_used,
                    ).where(ProviderCallRecord.run_id == run.run_id)
                        .order_by(ProviderCallRecord.id.desc()).limit(1)).one_or_none()
                    latest_run = {
                        "run_id": run.run_id, "site_id": run.site_id, "status": run.status,
                        "finished_at": run.finished_at.isoformat(),
                        "model_id": call.model_id if call else None,
                        "fallback_used": bool(call and (
                            call.fallback_used or call.instance_id in candidate_instance_ids[1:]
                        )),
                    }
            profiles.append(
                {
                    "platform_kind": "wordpress",
                    "connector_id": "wordpress_ai_connector",
                    "profile_id": spec.profile_id,
                    "group_id": spec.group_id,
                    "routing_intent": spec.routing_intent,
                    "label": spec.label,
                    "description": spec.description,
                    "tasks": list(spec.tasks),
                    "availability_state": (
                        "paused" if paused_runtime_feature(
                            ability_name="", execution_kind=spec.execution_kind,
                            profile_id=spec.profile_id,
                        ) else "active"
                    ),
                    "execution_kind": (
                        profile.execution_kind if profile is not None else spec.execution_kind
                    ),
                    "candidate_instance_ids": effective_candidate_instance_ids,
                    "configured_candidate_instance_ids": candidate_instance_ids,
                    "blocked_candidates": blocked_candidates,
                    "latest_run": latest_run,
                    "timeout_ms": int(policy.get("timeout_ms") or spec.timeout_ms),
                    "max_timeout_ms": spec.max_timeout_ms,
                    "allow_fallback": bool(policy.get("allow_fallback", spec.allow_fallback)),
                    "max_retries": int(policy.get("max_retries", spec.max_retries)),
                    "note": note,
                    "revision": str(binding.revision if binding is not None else ""),
                    "updated_at": (
                        binding.updated_at.isoformat()
                        if binding is not None and binding.updated_at is not None
                        else ""
                    ),
                    "status": (
                        "configured" if effective_candidate_instance_ids else "needs_candidates"
                    ),
                }
            )

        # Same effective chain as runtime; reading never seeds or changes it.
        text_source_id = WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID
        text_source = next(item for item in profiles if item["profile_id"] == text_source_id)
        read_only_profiles = [{
            "profile_id": TEXT_AI_PROFILE_ID,
            "selection_mode": "automatic",
            "source_profile_id": text_source_id,
            "status": text_source["status"],
            "candidates": [
                {
                    "instance_id": read_only_instance.instance_id,
                    "provider_id": read_only_instance.provider_id,
                    "provider_display_name": (
                        providers_by_id[read_only_instance.provider_id].display_name
                        if read_only_instance.provider_id in providers_by_id
                        else read_only_instance.provider_id
                    ),
                    "model_id": read_only_instance.model_id,
                    "upstream_model_id": (
                        str(
                            (models_by_id[read_only_instance.model_id].raw_json or {}).get(
                                "upstream_model_id"
                            )
                            or read_only_instance.model_id
                        )
                        if read_only_instance.model_id in models_by_id
                        else read_only_instance.model_id
                    ),
                }
                for instance_id in text_source["candidate_instance_ids"]
                if (read_only_instance := instances_by_id.get(instance_id)) is not None
                and instance_id not in blocks_by_id
            ],
        }]

    return {
        "contract_version": "cloud-hosted-runtime-profiles.v1",
        "surface": "admin_hosted_runtime_profiles",
        "projection_kind": "hosted_runtime_profile_configuration",
        "owner": "cloud_runtime",
        **HOSTED_PROFILE_CONTRACT,
        "available_instances": available_instances_by_kind,
        "unavailable_models": unavailable_models,
        "profiles": profiles,
        "read_only_profiles": read_only_profiles,
        "boundary": {
            "public_runtime_accepts_raw_model_instance": False,
            "results_write_posture": "suggestion_only",
            "admin_surface": "platform_admin_only",
            "cloud_owns": ["hosted_candidate_chain"],
            "local_plugin_owns": [
                "ability_truth",
                "workflow_truth",
                "prompt_truth",
                "router_truth",
                "adoption_truth",
                "final_write_truth",
            ],
            "direct_wordpress_write": False,
        },
    }


def _validate_hosted_runtime_profile_payload(
    database_url: str,
    payload: HostedRuntimeProfileSettingsPayload,
    *,
    require_complete: bool = True,
) -> tuple[list[HostedRuntimeProfilePayload], str]:
    if not payload.profiles:
        return [], "at least one hosted runtime profile is required"

    known_profile_ids = set(WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID)
    seen_profile_ids: set[str] = set()
    with get_session(database_url) as session:
        repository = CatalogRepository(session)
        connections = repository.list_enabled_provider_connections()
        provider_model_allowlist = provider_model_allowlist_from_connections(connections)
        route_identities = provider_route_identities(connections)
        for profile_payload in payload.profiles:
            profile_id = profile_payload.profile_id.strip()
            if profile_id not in known_profile_ids:
                return [], f"unsupported hosted runtime profile: {profile_id}"
            if profile_id in seen_profile_ids:
                return [], f"duplicate hosted runtime profile: {profile_id}"
            seen_profile_ids.add(profile_id)
            candidate_instance_ids = profile_payload.candidate_instance_ids
            if len(candidate_instance_ids) != len(set(candidate_instance_ids)):
                return [], f"profile {profile_id} includes duplicate candidate instances"
            if len(candidate_instance_ids) > 2:
                return [], f"profile {profile_id} supports at most two candidate instances"
            spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID[profile_id]
            if profile_payload.timeout_ms > spec.max_timeout_ms:
                return [], f"profile {profile_id} timeout_ms exceeds max {spec.max_timeout_ms}"

            if profile_id in TEXT_MODEL_CONSUMER_PROFILE_IDS:
                # A technical policy update can omit candidates; consumers never own slots.
                if candidate_instance_ids:
                    return [], f"profile {profile_id} uses the canonical text model chain"
                continue

            instances = repository.list_instances_by_ids(candidate_instance_ids)
            if len(instances) != len(candidate_instance_ids):
                found_ids = {instance.instance_id for instance in instances}
                missing = next(
                    instance_id for instance_id in candidate_instance_ids
                    if instance_id not in found_ids
                )
                return [], f"profile {profile_id} references unknown instance: {missing}"

            models_by_id = repository.models_by_id({row.model_id for row in instances})
            evidence_capability = spec.execution_kind
            verified = verified_route_instance_ids(
                repository, instances=instances, capability=evidence_capability,
                route_identities=route_identities,
            )
            for instance in instances:
                model = models_by_id.get(instance.model_id)
                if model is None:
                    return [], f"profile {profile_id} references an instance without a model"
                if not wordpress_ai_profile_supports_endpoint(
                    profile_id, instance.endpoint_variant
                ):
                    return [], (
                        f"profile {profile_id} cannot use endpoint {instance.endpoint_variant}"
                    )
                feature_compatible = model_supports_execution_kind(
                    model.feature, spec.execution_kind
                )
                if not feature_compatible:
                    return [], (
                        f"profile {profile_id} may only use {spec.execution_kind} instances"
                    )
                if evidence_capability in {
                    "text", "vision", "image_generation", "audio_generation",
                } and instance.instance_id not in verified:
                    return [], (
                        f"profile {profile_id} requires current verified "
                        f"{evidence_capability} evidence for instance {instance.instance_id}"
                    )
                if not _hosted_runtime_instance_is_routing_eligible(instance, model):
                    return [], (
                        f"profile {profile_id} may only use routing-eligible "
                        f"{spec.execution_kind} instances"
                    )
                if not provider_model_allowlist.allows(
                    provider_id=instance.provider_id,
                    model_id=instance.model_id,
                ):
                    return [], (
                        f"profile {profile_id} may only use models enabled "
                        f"for provider {instance.provider_id}: {instance.model_id}"
                    )

    missing_profile_ids = sorted(known_profile_ids - seen_profile_ids)
    if require_complete and missing_profile_ids:
        return [], (
            "hosted runtime profiles must replace the complete catalog; missing: "
            + ", ".join(missing_profile_ids)
        )

    return payload.profiles, ""


def _build_runtime_explanations(
    runtime_diagnostics: dict[str, Any] | None,
    *,
    site_id: str | None = None,
    account_id: str | None = None,
    subscription_id: str | None = None,
) -> list[dict[str, str]]:
    diagnostics = runtime_diagnostics or {}
    queue = _dict_value(diagnostics.get("queue"))
    callback = _dict_value(diagnostics.get("callback"))
    guard = _dict_value(diagnostics.get("guard"))
    items: list[dict[str, str]] = []

    if runtime_int(callback.get("failed")) > 0 or callback.get("pressure_state") in {
        "attention",
        "critical",
    }:
        items.append(
            {
                "state": "degraded",
                "explain_text": (
                    "Callback delivery is already degraded. Operator follow-up "
                    "should start from site runtime posture before widening "
                    "provider or customer support work."
                ),
                "next_step_kind": "site",
                "next_step_ref": str(site_id or ""),
            }
        )
    if runtime_int(queue.get("queued_runs")) > 0 or queue.get("pressure_state") in {
        "attention",
        "critical",
    }:
        items.append(
            {
                "state": "queued",
                "explain_text": (
                    "Queued or backlogged runs are accumulating. Confirm the "
                    "affected site first, then inspect provider or model surfaces "
                    "only if the queue remains the leading blocker."
                ),
                "next_step_kind": "site",
                "next_step_ref": str(site_id or ""),
            }
        )
    if runtime_int(guard.get("recent_events")) > 0:
        items.append(
            {
                "state": "policy_gated",
                "explain_text": (
                    "Recent guard events suggest a policy or throttle gate is "
                    "already affecting runtime behavior. Check commercial "
                    "entitlement and support visibility before treating this as a "
                    "pure execution-source failure."
                ),
                "next_step_kind": "subscription" if subscription_id else "account",
                "next_step_ref": str(subscription_id or account_id or ""),
            }
        )

    if not items:
        items.append(
            {
                "state": "ok",
                "explain_text": (
                    "Current runtime summary does not surface an immediate "
                    "operator-critical blocker."
                ),
                "next_step_kind": "site" if site_id else "account",
                "next_step_ref": str(site_id or account_id or ""),
            }
        )

    return items


def _record_service_failure(
    request: Request,
    *,
    event_kind: str,
    error: CommercialServiceError,
    payload_json: dict[str, Any] | None = None,
    account_id: str | None = None,
    site_id: str | None = None,
    key_id: str | None = None,
    subscription_id: str | None = None,
    plan_id: str | None = None,
    plan_version_id: str | None = None,
    scope_kind: str | None = None,
    scope_id: str | None = None,
) -> None:
    try:
        _get_commercial_service(request).record_service_audit_event(
            audit_context=_build_audit_context(request),
            event_kind=event_kind,
            outcome="error",
            account_id=account_id,
            site_id=site_id,
            key_id=key_id,
            subscription_id=subscription_id,
            plan_id=plan_id,
            plan_version_id=plan_version_id,
            scope_kind=scope_kind,
            scope_id=scope_id,
            payload_json={
                "error_code": error.error_code,
                "message": error.message,
                "request": payload_json or {},
            },
        )
    except Exception:
        return


@router.post("/accounts")
async def upsert_account(
    request: Request,
    payload: AccountPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.upsert_account,
            account_id=payload.account_id,
            name=payload.name,
            primary_email=payload.primary_email,
            status=payload.status,
            metadata_json=payload.metadata,
            bind_default_free=payload.bind_default_free,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="account.upsert",
            error=error,
            account_id=payload.account_id,
            scope_kind="account",
            scope_id=payload.account_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="account saved", data=result, revision="m6")


@router.get("/admin/accounts/creation-operations/{operation_id}")
async def confirm_admin_account_creation(
    request: Request, operation_id: str,
    primary_email: str = Query(min_length=1, max_length=320),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).confirm_admin_account_creation,
        operation_id=operation_id, primary_email=primary_email,
        audit_context=_build_audit_context(request),
    )
    return build_envelope(status="ok", message="creation confirmation", data=result, revision="m6")


@router.patch("/admin/accounts/{account_id}/operator-profile")
async def update_admin_account_operator_profile(
    request: Request, account_id: str, payload: AccountOperatorProfilePayload
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).update_account_operator_profile,
            account_id,
            fields=payload.model_dump(exclude_unset=True),
            audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request, event_kind="account.operator_profile.update", error=error,
            account_id=account_id, scope_kind="account", scope_id=account_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error, request=request)
    return build_envelope(status="ok", message="operator profile saved", data=result, revision="m6")


@router.post("/admin/accounts/{account_id}/suspend")
async def suspend_admin_account(
    request: Request,
    account_id: str,
    payload: AccountStatusPayload | None = None,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.set_account_status,
            account_id,
            status="suspended",
            reason=payload.reason if payload is not None else "",
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="account.suspend",
            error=error,
            account_id=account_id,
            scope_kind="account",
            scope_id=account_id,
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="admin account suspended",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="account.suspend",
                scope_kind="account",
                scope_id=account_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=f"Account {account_id} is now suspended.",
                account_id=account_id,
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/admin/accounts/{account_id}/restore")
async def restore_admin_account(
    request: Request,
    account_id: str,
    payload: AccountStatusPayload | None = None,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.set_account_status,
            account_id,
            status="active",
            reason=payload.reason if payload is not None else "",
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="account.restore",
            error=error,
            account_id=account_id,
            scope_kind="account",
            scope_id=account_id,
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="admin account restored",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="account.restore",
                scope_kind="account",
                scope_id=account_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=f"Account {account_id} is now active.",
                account_id=account_id,
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/sites")
async def provision_site(
    request: Request,
    payload: SiteProvisionPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.provision_site,
            site_id=payload.site_id,
            account_id=payload.account_id,
            name=payload.name,
            status=payload.status,
            site_url=payload.site_url,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site.provision",
            error=error,
            account_id=payload.account_id,
            site_id=payload.site_id,
            scope_kind="site",
            scope_id=payload.site_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site provisioned", data=result, revision="m6")


@router.post("/accounts/{account_id}/members")
async def upsert_account_member_access(
    request: Request,
    account_id: str,
    payload: AccountMemberAccessPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.upsert_account_member_access,
            account_id=account_id,
            email=payload.email,
            status=payload.status,
            site_id=payload.site_id,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="account_membership.upsert",
            error=error,
            account_id=account_id,
            scope_kind="account_membership",
            scope_id=account_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="account member access saved",
        data=result,
        revision="m6",
    )


@router.post("/sites/{site_id}/activate")
async def activate_site(request: Request, site_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.activate_site,
            site_id, audit_context=audit_context
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site.activate",
            error=error,
            site_id=site_id,
            scope_kind="site",
            scope_id=site_id,
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site activated", data=result, revision="m6")


@router.post("/sites/{site_id}/suspend")
async def suspend_site(
    request: Request,
    site_id: str,
    payload: SiteStatusPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.suspend_site,
            site_id,
            reason=payload.reason,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site.suspend",
            error=error,
            site_id=site_id,
            scope_kind="site",
            scope_id=site_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site suspended", data=result, revision="m6")


@router.get("/sites/{site_id}/keys")
async def list_site_keys(
    request: Request,
    site_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_site_keys,
            site_id,
            limit=limit,
            offset=offset,
        )
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(status="ok", message="site keys loaded", data=result, revision="m6")


@router.post("/sites/{site_id}/keys")
async def issue_site_key(
    request: Request,
    site_id: str,
    payload: SiteKeyPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.issue_site_key,
            site_id=site_id,
            key_id=payload.key_id,
            secret=payload.secret,
            scopes=payload.scopes,
            label=payload.label,
            expires_at=payload.expires_at,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site_key.issue",
            error=error,
            site_id=site_id,
            key_id=payload.key_id,
            scope_kind="site_key",
            scope_id=payload.key_id or "",
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site key issued", data=result, revision="m6")


@router.post("/sites/{site_id}/keys/{key_id}/rotate")
async def rotate_site_key(
    request: Request,
    site_id: str,
    key_id: str,
    payload: SiteKeyPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.rotate_site_key,
            site_id=site_id,
            key_id=key_id,
            next_key_id=payload.key_id,
            secret=payload.secret,
            scopes=payload.scopes if payload.scopes else None,
            label=payload.label,
            expires_at=payload.expires_at,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site_key.rotate",
            error=error,
            site_id=site_id,
            key_id=key_id,
            scope_kind="site_key",
            scope_id=key_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site key rotated", data=result, revision="m6")


@router.post("/sites/{site_id}/keys/{key_id}/revoke")
async def revoke_site_key(
    request: Request,
    site_id: str,
    key_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.revoke_site_key,
            site_id=site_id,
            key_id=key_id,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site_key.revoke",
            error=error,
            site_id=site_id,
            key_id=key_id,
            scope_kind="site_key",
            scope_id=key_id,
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site key revoked", data=result, revision="m6")


@router.post("/sites/{site_id}/keys/{key_id}/expire")
async def expire_site_key(
    request: Request,
    site_id: str,
    key_id: str,
    payload: KeyExpirePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.expire_site_key,
            site_id=site_id,
            key_id=key_id,
            expires_at=payload.expires_at,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="site_key.expire",
            error=error,
            site_id=site_id,
            key_id=key_id,
            scope_kind="site_key",
            scope_id=key_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(status="ok", message="site key expired", data=result, revision="m6")


@router.post("/plans")
async def upsert_plan(
    request: Request,
    payload: PlanPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.upsert_plan,
            plan_id=payload.plan_id,
            name=payload.name,
            status=payload.status,
            description=payload.description,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="plan.upsert",
            error=error,
            plan_id=payload.plan_id,
            scope_kind="plan",
            scope_id=payload.plan_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="plan saved",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="plan.upsert",
                scope_kind="plan",
                scope_id=payload.plan_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Plan {payload.plan_id} is now saved on the commercial truth plane."
                ),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/plans/{plan_id}/versions")
async def publish_plan_version(
    request: Request,
    plan_id: str,
    payload: PlanVersionPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.publish_plan_version,
            plan_id=plan_id,
            plan_version_id=payload.plan_version_id,
            version_label=payload.version_label,
            status=payload.status,
            currency=payload.currency,
            entitlements_json=payload.entitlements,
            budgets_json=payload.budgets,
            concurrency_json=payload.concurrency,
            policy_json=payload.policy,
            metadata_json=payload.metadata,
            sales_price_cny=payload.sales_price_cny,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="plan_version.publish",
            error=error,
            plan_id=plan_id,
            plan_version_id=payload.plan_version_id,
            scope_kind="plan_version",
            scope_id=payload.plan_version_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="plan version published",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="plan_version.publish",
                scope_kind="plan_version",
                scope_id=payload.plan_version_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Plan version {payload.plan_version_id} is now published. "
                    "Existing subscriptions on this plan use the latest package values."
                ),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/admin/accounts/{account_id}/subscription")
@router.patch("/admin/accounts/{account_id}/subscription")
async def upsert_account_subscription(
    request: Request,
    account_id: str,
    payload: SubscriptionPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.upsert_account_subscription,
            subscription_id=payload.subscription_id,
            account_id=account_id,
            plan_id=payload.plan_id,
            plan_version_id=payload.plan_version_id,
            status=payload.status,
            current_period_start_at=payload.current_period_start_at,
            current_period_end_at=payload.current_period_end_at,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="subscription.upsert",
            error=error,
            account_id=account_id,
            subscription_id=payload.subscription_id,
            plan_id=payload.plan_id,
            plan_version_id=payload.plan_version_id,
            scope_kind="subscription",
            scope_id=payload.subscription_id or "",
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="account subscription saved",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="subscription.upsert",
                scope_kind="subscription",
                scope_id=str(
                    result.get("subscription_id") or payload.subscription_id or account_id
                ),
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Account {account_id} now resolves to subscription "
                    f"{result.get('subscription_id') or payload.subscription_id or account_id}."
                ),
                account_id=account_id,
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/admin/accounts/{account_id}/subscription/suspend")
async def suspend_account_subscription(request: Request, account_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.suspend_account_subscription,
            account_id, audit_context=audit_context
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="subscription.suspend",
            error=error,
            account_id=account_id,
            scope_kind="subscription",
            scope_id=account_id,
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="account subscription suspended",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="subscription.suspend",
                scope_kind="subscription",
                scope_id=str(result.get("subscription_id") or account_id),
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Current subscription coverage for account {account_id} is now suspended."
                ),
                account_id=str(result.get("account_id") or ""),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/subscriptions/{subscription_id}/topup")
async def apply_subscription_topup(
    request: Request,
    subscription_id: str,
    payload: SubscriptionTopUpPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.apply_operator_managed_subscription_topup,
            subscription_id=subscription_id,
            pack_id="",
            ai_credits_increment=payload.ai_credits_increment,
            runs_increment=payload.runs_increment,
            tokens_increment=payload.tokens_increment,
            cost_cny_increment=payload.cost_cny_increment,
            reason=payload.reason,
            note=payload.note,
            target_period_start_at=payload.target_period_start_at,
            target_period_end_at=payload.target_period_end_at,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="subscription.topup",
            error=error,
            subscription_id=subscription_id,
            scope_kind="subscription",
            scope_id=subscription_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="subscription top-up applied",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="subscription.topup",
                scope_kind="subscription",
                scope_id=subscription_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Subscription {subscription_id} now has operator-managed "
                    "budget headroom added "
                    f"for the current billing period"
                    + (
                        f" via pack {_dict_value(result.get('topup')).get('pack_id')}."
                        if str(_dict_value(result.get("topup")).get("pack_id") or "").strip()
                        else "."
                    )
                ),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/payments/orders")
async def create_payment_order(request: Request, payload: PaymentOrderPayload) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.create_payment_order,
            account_id=payload.account_id,
            plan_id=payload.plan_id,
            plan_version_id=payload.plan_version_id,
            amount=payload.amount,
            currency=payload.currency,
            provider=payload.provider,
            subject=payload.subject,
            site_id=payload.site_id,
            refund_window_days=payload.refund_window_days,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="payment.order.create",
            error=error,
            account_id=payload.account_id,
            plan_id=payload.plan_id,
            plan_version_id=payload.plan_version_id,
            scope_kind="payment_order",
            scope_id=payload.account_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="payment order created",
        data=result,
        revision="m6",
    )


@router.get("/payments/credit-packs")
async def list_credit_packs(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    credit_packs = await run_in_threadpool(
        _get_commercial_service(request).list_credit_packs,
    )
    return build_envelope(
        status="ok",
        message="credit packs loaded",
        data=credit_packs,
        revision="m6",
    )


@router.get("/admin/credit-packs")
async def get_admin_credit_pack_catalog(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    catalog = await run_in_threadpool(
        _get_commercial_service(request).get_admin_credit_pack_catalog,
    )
    return build_envelope(
        status="ok",
        message="credit pack catalog loaded",
        data=catalog,
        revision="m6",
    )


@router.get("/admin/credit-packs/operations/{operation_id}")
async def confirm_admin_credit_pack_catalog(
    request: Request, operation_id: str,
    expected_revision: str = Query(min_length=1, max_length=128),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).confirm_admin_credit_pack_catalog,
        operation_id=operation_id, expected_revision=expected_revision,
        audit_context=_build_audit_context(request),
    )
    return build_envelope(
        status="ok", message="credit pack operation confirmation", data=result, revision="m6",
    )


@router.patch("/admin/credit-packs")
async def update_admin_credit_pack_catalog(
    request: Request,
    payload: CreditPackCatalogPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    payload_items = [item.model_dump() for item in payload.items]
    try:
        result = await run_in_threadpool(
            service.update_admin_credit_pack_catalog,
            items=payload_items,
            expected_revision=payload.expected_revision,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="payment.credit_pack_catalog.update",
            error=error,
            scope_kind="service_setting",
            scope_id="commercial_credit_pack_catalog",
            payload_json={"items": payload_items},
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="credit pack catalog updated",
        data=result,
        revision="m6",
    )


@router.post("/payments/credit-pack-orders")
async def create_credit_pack_payment_order(
    request: Request,
    payload: CreditPackPaymentOrderPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.create_credit_pack_payment_order,
            account_id=payload.account_id,
            pack_id=payload.pack_id,
            provider=payload.provider,
            site_id=payload.site_id,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="payment.credit_pack_order.create",
            error=error,
            account_id=payload.account_id,
            scope_kind="payment_order",
            scope_id=payload.account_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="credit pack payment order created",
        data=result,
        revision="m6",
    )


@router.post("/payments/orders/{order_id}/mark-paid")
async def mark_payment_order_paid(
    request: Request,
    order_id: str,
    payload: PaymentSucceededPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.mark_payment_order_paid,
            order_id=order_id,
            provider_trade_no=payload.provider_trade_no,
            provider_event_id=payload.provider_event_id,
            paid_at=payload.paid_at,
            amount=payload.amount,
            raw_event=payload.raw_event,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="payment.order.paid",
            error=error,
            scope_kind="payment_order",
            scope_id=order_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="payment order marked paid",
        data=result,
        revision="m6",
    )


@router.post("/payments/orders/{order_id}/refunds")
async def request_payment_refund(
    request: Request,
    order_id: str,
    payload: PaymentRefundPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.request_payment_refund,
            order_id=order_id,
            amount=payload.amount,
            reason=payload.reason,
            metadata_json=payload.metadata,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="payment.refund.request",
            error=error,
            scope_kind="payment_order",
            scope_id=order_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="payment refund requested",
        data=result,
        revision="m6",
    )


@router.post("/payments/refunds/{refund_id}/mark-succeeded")
async def mark_payment_refund_succeeded(
    request: Request,
    refund_id: str,
    payload: PaymentRefundSucceededPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.mark_payment_refund_succeeded,
            refund_id=refund_id,
            provider_refund_no=payload.provider_refund_no,
            provider_event_id=payload.provider_event_id,
            succeeded_at=payload.succeeded_at,
            raw_event=payload.raw_event,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="payment.refund.succeeded",
            error=error,
            scope_kind="payment_refund",
            scope_id=refund_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="payment refund marked succeeded",
        data=result,
        revision="m6",
    )


@router.get("/payments/refunds/{refund_id}")
async def get_payment_refund(request: Request, refund_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    try:
        result = await run_in_threadpool(service.get_payment_refund, refund_id=refund_id)
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="payment refund loaded",
        data=result,
        revision="m6",
    )


@router.post("/payments/refunds/{refund_id}/reconcile")
async def reconcile_payment_refund(request: Request, refund_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    try:
        result = await run_in_threadpool(
            service.reconcile_payment_refund,
            refund_id=refund_id,
        )
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="payment refund reconciliation state loaded",
        data=result,
        revision="m6",
    )


@router.post("/admin/accounts/{account_id}/subscription/cancel")
async def cancel_account_subscription(request: Request, account_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.cancel_account_subscription,
            account_id, audit_context=audit_context
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="subscription.cancel",
            error=error,
            account_id=account_id,
            scope_kind="subscription",
            scope_id=account_id,
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="account subscription canceled",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="subscription.cancel",
                scope_kind="subscription",
                scope_id=str(result.get("subscription_id") or account_id),
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Current subscription coverage for account {account_id} is now canceled."
                ),
                account_id=str(result.get("account_id") or ""),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.get("/sites/{site_id}/usage-meter")
async def inspect_usage_meter(
    request: Request,
    site_id: str,
    limit: int = Query(default=50, ge=1, le=200),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).inspect_usage_meter,
            site_id, limit=limit
        )
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="usage meter loaded",
        data=result,
        revision="m6",
    )


@router.get("/sites/{site_id}/billing-snapshots")
async def list_billing_snapshots(request: Request, site_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_billing_snapshots,
            site_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="billing snapshots loaded",
        data=result,
        revision="m6",
    )


@router.get("/sites/{site_id}/billing-snapshots/reconciliation")
async def reconcile_billing_snapshot(request: Request, site_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).reconcile_billing_snapshot,
            site_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="billing snapshot reconciliation loaded",
        data=result,
        revision="m6",
    )


@router.post("/sites/{site_id}/billing-snapshots/rebuild")
async def rebuild_billing_snapshot(request: Request, site_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.rebuild_billing_snapshot,
            site_id, audit_context=audit_context
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="billing_snapshot.rebuild",
            error=error,
            site_id=site_id,
            scope_kind="billing_snapshot",
            scope_id=site_id,
        )
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="billing snapshot rebuilt",
        data=result,
        revision="m6",
    )


@router.get("/sites/{site_id}/commercial-policy")
async def inspect_commercial_policy(request: Request, site_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).inspect_commercial_policy,
            site_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error)
    return build_envelope(
        status="ok",
        message="commercial policy loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/overview")
async def get_admin_overview(
    request: Request,
    usage_window_days: int = Query(default=7, ge=1, le=90),
    audit_window_minutes: int = Query(default=1440, ge=1, le=10080),
    runtime_recent_minutes: int = Query(default=60, ge=1, le=1440),
    hosted_model_recent_minutes: int = Query(default=1440, ge=1, le=10080),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    service = _get_commercial_service(request)
    try:
        result = await run_in_threadpool(
            service.get_admin_overview,
            usage_window_days=usage_window_days,
            audit_window_minutes=audit_window_minutes,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    ready_report = await services.get_ready_report()
    operational_readiness = await run_in_threadpool(
        ObservabilityService(services.settings).build_operational_readiness,
        ready_report=ready_report
    )
    result["operational_readiness"] = _build_admin_operational_readiness_projection(
        operational_readiness
    )
    operational_summary = _dict_value(operational_readiness.get("summary"))
    operational_runtime = _dict_value(operational_summary.get("runtime"))
    runtime_service = RuntimeService(services.settings.database_url)
    result["runtime_diagnostics"] = _dict_value(operational_runtime.get("summary"))
    runtime_telemetry = runtime_service.get_runtime_telemetry_diagnostics(
        recent_minutes=hosted_model_recent_minutes,
        limit=10,
    )
    runtime_telemetry_projection = {
        "filters": runtime_telemetry.get("filters", {}),
        "generated_at": runtime_telemetry.get("generated_at", ""),
        "totals": runtime_telemetry.get("totals", {}),
        "alert_summary": runtime_telemetry.get("alert_summary", {}),
        "boundary": runtime_telemetry.get("boundary", {}),
    }
    result["runtime_telemetry"] = runtime_telemetry_projection
    attention_subscriptions = _dict_list(result.get("attention_subscriptions"))
    first_attention = attention_subscriptions[0] if attention_subscriptions else {}
    first_attention_account_id = ""
    first_attention_site_id = ""
    first_attention_subscription_id = ""
    if isinstance(first_attention, dict):
        first_attention_account_id = str(
            _dict_value(first_attention.get("account")).get("account_id")
            or first_attention.get("account_id")
            or ""
        )
        first_attention_site_id = str(
            _dict_value(first_attention.get("site")).get("site_id")
            or first_attention.get("site_id")
            or ""
        )
        first_attention_subscription_id = str(
            _dict_value(first_attention.get("subscription")).get("subscription_id")
            or first_attention.get("subscription_id")
            or ""
        )
    result["runtime_operator_explanations"] = _build_runtime_explanations(
        _dict_value(result.get("runtime_diagnostics")),
        site_id=first_attention_site_id,
        account_id=first_attention_account_id,
        subscription_id=first_attention_subscription_id,
    )
    result["operator_projection"] = _build_admin_overview_operator_projection(result)
    return build_envelope(
        status="ok",
        message="admin overview loaded",
        data=result,
        revision="m7",
    )


@router.get("/admin/coverage-work-queue")
async def get_admin_coverage_work_queue(
    request: Request,
    q: str | None = Query(default=None, max_length=191),
    status: Literal["all", "needs_action", "error", "warning", "ok", "inactive"] = Query(
        default="all"
    ),
    reason: str | None = Query(default=None, max_length=191),
    sort: Literal["priority", "expiry", "customer"] = Query(default="priority"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_coverage_work_queue,
            q=q,
            status=status,
            reason=reason,
            sort=sort,
            offset=offset,
            limit=limit,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin coverage work queue loaded",
        data=result,
        revision="m2",
    )


@router.get("/advisor/runtime")
async def get_runtime_advisor(
    request: Request,
    site_id: str | None = Query(default=None, max_length=191),
    recent_minutes: int = Query(default=60, ge=1, le=1440),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    result = await run_in_threadpool(
        _get_advisor_service(request).get_runtime_advisor,
        site_id=site_id,
        recent_minutes=recent_minutes,
    )
    return build_envelope(
        status="ok",
        message="runtime advisor loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/commercial")
async def get_commercial_advisor(
    request: Request,
    usage_window_days: int = Query(default=7, ge=1, le=90),
    audit_window_minutes: int = Query(default=1440, ge=1, le=10080),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    result = await run_in_threadpool(
        _get_advisor_service(request).get_commercial_advisor,
        usage_window_days=usage_window_days,
        audit_window_minutes=audit_window_minutes,
    )
    return build_envelope(
        status="ok",
        message="commercial advisor loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/routing")
async def get_routing_advisor(
    request: Request,
    site_id: str = Query(min_length=1, max_length=191),
    range_filter: str = Query(default="24h", alias="range", max_length=16),
    limit: int = Query(default=25, ge=1, le=1000),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    try:
        result = await run_in_threadpool(
            _get_advisor_service(request).get_routing_advisor,
            site_id=site_id,
            filters={"range": range_filter, "limit": limit},
        )
    except ValueError:
        return JSONResponse(
            status_code=400,
            content=build_envelope(
                status="error",
                error_code="advisor.invalid_routing_window",
                message="invalid routing advisor request",
                data={"site_id": site_id, "range": range_filter, "limit": limit},
                revision="m1",
            ),
        )
    return build_envelope(
        status="ok",
        message="routing advisor loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/site-diagnostics")
async def get_site_diagnostic_advisor(
    request: Request,
    site_id: str = Query(min_length=1, max_length=191),
    window_hours: int = Query(default=24, ge=1, le=168),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    result = await run_in_threadpool(
        _get_advisor_service(request).get_site_diagnostic_advisor,
        site_id=site_id,
        window_hours=window_hours,
    )
    return build_envelope(
        status="ok",
        message="site diagnostic advisor loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/operations")
async def get_operations_advisor(
    request: Request,
    site_id: str | None = Query(default=None, max_length=191),
    range_filter: str = Query(default="24h", alias="range", max_length=16),
    usage_window_days: int = Query(default=7, ge=1, le=90),
    audit_window_minutes: int = Query(default=1440, ge=1, le=10080),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    result = await run_in_threadpool(
        _get_advisor_service(request).get_operations_advisor,
        site_id=site_id,
        window_hours=_advisor_range_to_hours(range_filter),
        usage_window_days=usage_window_days,
        audit_window_minutes=audit_window_minutes,
    )
    return build_envelope(
        status="ok",
        message="operations advisor loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/ops-summary")
async def get_ops_summary_advisor(
    request: Request,
    scope: str = Query(default="runtime", max_length=32),
    site_id: str | None = Query(default=None, max_length=191),
    draft_kind: str = Query(default="support_reply", max_length=32),
    recent_minutes: int = Query(default=60, ge=1, le=1440),
    usage_window_days: int = Query(default=7, ge=1, le=90),
    audit_window_minutes: int = Query(default=1440, ge=1, le=10080),
    range_filter: str = Query(default="24h", alias="range", max_length=16),
    limit: int = Query(default=25, ge=1, le=1000),
    provider_id: str = Query(default="", max_length=64),
    model_id: str = Query(default="", max_length=191),
    force_refresh: bool = Query(default=False),
    cache_ttl_seconds: int = Query(default=1800, ge=0, le=86400),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    try:
        result = await run_in_threadpool(
            _get_advisor_service(request).get_ops_summary,
            scope=scope,
            site_id=site_id,
            draft_kind=draft_kind,
            recent_minutes=recent_minutes,
            usage_window_days=usage_window_days,
            audit_window_minutes=audit_window_minutes,
            range_filter=range_filter,
            limit=limit,
            provider_id=provider_id,
            model_id=model_id,
            force_refresh=force_refresh,
            cache_ttl_seconds=cache_ttl_seconds,
        )
    except ValueError:
        return JSONResponse(
            status_code=400,
            content=build_envelope(
                status="error",
                error_code="advisor.invalid_ops_summary_request",
                message="invalid ops summary request",
                data={"scope": scope, "site_id": site_id or ""},
                revision="m1",
            ),
        )
    return build_envelope(
        status="ok",
        message="ops summary advisor loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/ops-summary-preview")
async def get_ops_summary_preview_advisor(
    request: Request,
    scope: str = Query(default="runtime", max_length=32),
    site_id: str | None = Query(default=None, max_length=191),
    draft_kind: str = Query(default="support_reply", max_length=32),
    recent_minutes: int = Query(default=60, ge=1, le=1440),
    usage_window_days: int = Query(default=7, ge=1, le=90),
    audit_window_minutes: int = Query(default=1440, ge=1, le=10080),
    range_filter: str = Query(default="24h", alias="range", max_length=16),
    limit: int = Query(default=25, ge=1, le=1000),
    provider_id: str = Query(default="", max_length=64),
    model_id: str = Query(default="", max_length=191),
    force_refresh: bool = Query(default=False),
    cache_ttl_seconds: int = Query(default=1800, ge=0, le=86400),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    try:
        result = await run_in_threadpool(
            _get_advisor_service(request).get_ops_summary_preview,
            scope=scope,
            site_id=site_id,
            draft_kind=draft_kind,
            recent_minutes=recent_minutes,
            usage_window_days=usage_window_days,
            audit_window_minutes=audit_window_minutes,
            range_filter=range_filter,
            limit=limit,
            provider_id=provider_id,
            model_id=model_id,
            force_refresh=force_refresh,
            cache_ttl_seconds=cache_ttl_seconds,
        )
    except ValueError:
        return JSONResponse(
            status_code=400,
            content=build_envelope(
                status="error",
                error_code="advisor.invalid_ops_summary_preview_request",
                message="invalid ops summary preview request",
                data={"scope": scope, "site_id": site_id or ""},
                revision="m1",
            ),
        )
    return build_envelope(
        status="ok",
        message="ops summary preview loaded",
        data=result,
        revision="m1",
    )


@router.post("/advisor/ops-summary-review")
async def review_ops_summary_disclosure(
    request: Request,
    payload: OpsSummaryDisclosureReviewPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    if OPERATIONS_ADVISOR_PAUSED:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="advisor.feature_paused",
                message="Operations Advisor is temporarily paused",
                data={"feature": "operations_advisor", "retryable": False},
                revision="m1",
            ),
        )
    try:
        actor_context = _build_audit_context(request)
        result = await run_in_threadpool(
            _get_advisor_service(request).review_ops_summary_disclosure,
            cache_key=payload.cache_key,
            review_status=payload.review_status,
            actor_ref=actor_context.actor_ref,
            note=payload.note,
        )
    except ValueError:
        return JSONResponse(
            status_code=400,
            content=build_envelope(
                status="error",
                error_code="advisor.invalid_ops_summary_review_request",
                message="invalid ops summary review request",
                data={"cache_key": payload.cache_key},
                revision="m1",
            ),
        )
    return build_envelope(
        status="ok",
        message="ops summary disclosure review saved",
        data=result,
        revision="m1",
    )


@router.get("/advisor/ops-summary-history")
async def list_ops_summary_history(
    request: Request,
    site_id: str | None = Query(default=None, max_length=191),
    scope: str = Query(default="", max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_advisor_service(request).list_ops_summary_history,
        site_id=site_id,
        scope=scope,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="ops summary history loaded",
        data=result,
        revision="m1",
    )


@router.get("/advisor/ops-summary-value")
async def get_ops_summary_value_metrics(
    request: Request,
    site_id: str | None = Query(default=None, max_length=191),
    scope: str = Query(default="", max_length=64),
    window_days: int = Query(default=7, ge=1, le=90),
    limit: int = Query(default=10, ge=1, le=50),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_advisor_service(request).get_ops_summary_value_metrics,
        site_id=site_id,
        scope=scope,
        window_days=window_days,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="ops summary value metrics loaded",
        data=result,
        revision="m1",
    )


@router.get("/admin/accounts")
async def list_admin_accounts(
    request: Request,
    q: str | None = Query(default=None, max_length=128),
    status: str | None = Query(default=None),
    expires_before: datetime | None = Query(default=None),  # noqa: B008
    coverage_state: str | None = Query(default=None),
    package_kind: str | None = Query(default=None),
    top_plan_id: str | None = Query(default=None),
    exclude_internal: bool = Query(default=False),
    sort: str = Query(default="created_at", pattern="^(created_at|display_name|risk)$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_admin_accounts,
            q=q,
            status=status,
            expires_before=expires_before,
            coverage_state=coverage_state,
            package_kind=package_kind,
            top_plan_id=top_plan_id,
            exclude_internal=exclude_internal,
            sort=sort,
            offset=offset,
            limit=limit,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin accounts loaded",
        data=result,
        revision="m7",
    )


@router.get("/admin/support-requests")
async def list_admin_support_requests(
    request: Request,
    status: str = Query(default="", max_length=32),
    topic: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=191),
    attention: str = Query(
        default="",
        pattern="^(|waiting_for_operator|overdue)$",
    ),
    sort: str = Query(default="risk", pattern="^(risk|updated_at)$"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_admin_support_requests,
            status=status,
            topic=topic,
            query=q,
            attention=attention,
            sort=sort,
            limit=limit,
            offset=offset,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="support requests loaded",
        data=result,
        revision="m7",
    )


@router.get("/admin/support-requests/{request_id}")
async def get_admin_support_request(request: Request, request_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_support_request,
            request_id=request_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="support request loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/support-requests/{request_id}/operations/{operation_id}")
async def confirm_admin_support_operation(
    request: Request,
    request_id: str,
    operation_id: str,
    action: str = Query(pattern="^(message|attachment|status)$"),
    digest: str = Query(pattern="^[a-f0-9]{64}$"),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).confirm_admin_support_operation,
        request_id=request_id,
        operation_id=operation_id,
        action=action,
        digest=digest,
        audit_context=_build_audit_context(request),
    )
    return build_envelope(
        status="ok", message="support operation evidence loaded", data=result, revision="m6"
    )


@router.post("/admin/support-requests/{request_id}/messages")
async def create_admin_support_request_message(
    request: Request,
    request_id: str,
    payload: AdminSupportRequestMessagePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).create_admin_support_request_message,
            request_id=request_id,
            body=payload.body,
            visibility=payload.visibility,
            audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    notification = (
        {"attempted": False, "delivered": False, "reason": "operation_replayed"}
        if result.get("replayed")
        else _send_support_request_update_notification(request, result=result)
    )
    return build_envelope(
        status="ok",
        message="support request message created",
        data={**result, "notification": notification},
        revision="m6",
    )


@router.post("/admin/support-requests/{request_id}/attachments")
async def create_admin_support_request_attachment(
    request: Request,
    request_id: str,
    payload: AdminSupportRequestAttachmentPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).create_admin_support_request_attachment,
            request_id=request_id,
            filename=payload.filename,
            content_type=payload.content_type,
            content_base64=payload.content_base64,
            visibility=payload.visibility,
            message_id=payload.message_id,
            audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="support request attachment created",
        data=result,
        revision="m6",
    )


@router.get("/admin/support-requests/{request_id}/attachments/{attachment_id}")
async def get_admin_support_request_attachment(
    request: Request,
    request_id: str,
    attachment_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_support_request_attachment,
            request_id=request_id,
            attachment_id=attachment_id,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="support request attachment loaded",
        data=result,
        revision="m6",
    )


@router.patch("/admin/support-requests/{request_id}")
async def update_admin_support_request(
    request: Request,
    request_id: str,
    payload: AdminSupportRequestUpdatePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).update_admin_support_request,
            request_id=request_id,
            status=payload.status,
            admin_note=payload.admin_note,
            audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="support request updated",
        data={"request": result, "operation_receipt": result.get("operation_receipt")},
        revision="m6",
    )


@router.get("/admin/accounts/{account_id}")
async def get_admin_account(
    request: Request,
    account_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_account,
            account_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin account loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/accounts/{account_id}/quota-summary")
async def get_admin_account_quota_summary(
    request: Request,
    account_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_account_quota_summary,
            account_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin account quota summary loaded",
        data=result,
        revision="m6",
    )


@router.post("/admin/accounts/{account_id}/agency-quotes")
async def create_admin_account_agency_quote(
    request: Request,
    account_id: str,
    payload: AgencyQuotePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).create_account_agency_quote,
            account_id=account_id,
            amount_cny=payload.amount_cny,
            valid_days=payload.valid_days,
            trial_enabled=payload.trial_enabled,
            trial_ai_credit_limit=payload.trial_ai_credit_limit,
            audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="Agency quote created",
        data={"offer": result},
        revision="m8",
    )


@router.post("/admin/accounts/{account_id}/agency-trial")
async def approve_admin_account_agency_trial(
    request: Request,
    account_id: str,
    payload: AgencyTrialApprovalPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).start_account_plan_trial,
            account_id=account_id,
            tier_id="agency",
            principal_id=payload.principal_id,
            site_domain=payload.site_domain,
            approved_by_principal_id=audit_context.actor_ref,
            trial_ai_credit_limit=payload.trial_ai_credit_limit,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="Agency trial approved",
        data=result,
        revision="m8",
    )


@router.get("/admin/accounts/{account_id}/credit-ledger")
async def get_admin_account_credit_ledger(
    request: Request,
    account_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    source_type: str | None = Query(default=None),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_account_credit_ledger,
            account_id,
            limit=limit,
            offset=offset,
            source_type=source_type,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin account credit ledger loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/portal-users")
async def list_admin_portal_users(
    request: Request,
    q: str | None = Query(default=None, max_length=191),
    source: str | None = Query(default="portal_self_registration", max_length=64),
    status: str | None = Query(default=None, max_length=32),
    package_alias: str | None = Query(default=None, max_length=64),
    qq_bound: bool | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_admin_portal_users,
            q=q,
            source=source,
            status=status,
            package_alias=package_alias,
            qq_bound=qq_bound,
            offset=offset,
            limit=limit,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin portal users loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/portal-users/{principal_id}/audit")
async def get_admin_portal_user_audit(
    request: Request,
    principal_id: str,
    limit: int = Query(default=50, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_portal_user_audit,
            principal_id=principal_id,
            limit=limit,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin portal user audit loaded",
        data=result,
        revision="m6",
    )


@router.post("/admin/portal-users/batch-disable")
async def batch_disable_admin_portal_users(
    request: Request,
    payload: PortalUsersBatchDisablePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.batch_disable_admin_portal_users,
            principal_ids=payload.principal_ids,
            reason=payload.reason,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="portal_user.batch_disable",
            error=error,
            scope_kind="portal_user_batch",
            scope_id=str(_build_audit_context(request).idempotency_key or ""),
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error, request=request)
    totals = _dict_value(result.get("totals")) if isinstance(result, dict) else {}
    return build_envelope(
        status="ok",
        message="admin portal users batch disabled",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="portal_user.batch_disable",
                scope_kind="portal_user_batch",
                scope_id=str(audit_context.idempotency_key or ""),
                outcome="succeeded" if int(totals.get("failed") or 0) == 0 else "partial",
                audit_state="persisted",
                effective_summary=(
                    f"Batch disable processed {int(totals.get('attempted') or 0)} "
                    f"portal users with {int(totals.get('failed') or 0)} failures."
                ),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.post("/admin/portal-users/{principal_id}/disable")
async def disable_admin_portal_user(
    request: Request,
    principal_id: str,
    payload: PortalUserDisablePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.disable_admin_portal_user,
            principal_id=principal_id,
            reason=payload.reason,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="portal_user.disable",
            error=error,
            scope_kind="principal",
            scope_id=principal_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error, request=request)
    disable_outcome = str(result.get("outcome") or "disabled")
    effective_summary = (
        f"Principal {principal_id} was already disabled; active portal access remains revoked."
        if disable_outcome == "already_disabled"
        else f"Principal {principal_id} was disabled and active portal access was revoked."
    )
    return build_envelope(
        status="ok",
        message="admin portal user disabled",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="portal_user.disable",
                scope_kind="principal",
                scope_id=principal_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=effective_summary,
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.get("/admin/accounts/{account_id}/credit-ledger/adjustments/{operation_id}")
async def get_admin_account_credit_adjustment(
    request: Request, account_id: str, operation_id: str
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).get_admin_account_credit_adjustment,
            account_id, operation_id=operation_id, audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok", message="credit adjustment confirmation", data=result, revision="m6"
    )


@router.post("/admin/accounts/{account_id}/credit-ledger/adjustments")
async def apply_admin_account_credit_adjustment(
    request: Request,
    account_id: str,
    payload: AccountCreditAdjustmentPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    service = _get_commercial_service(request)
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            service.apply_admin_account_credit_adjustment,
            account_id=account_id,
            event_type=payload.event_type,
            ai_credit_delta=payload.ai_credit_delta,
            reason=payload.reason,
            note=payload.note,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        _record_service_failure(
            request,
            event_kind="credit_ledger.adjustment",
            error=error,
            account_id=account_id,
            scope_kind="account",
            scope_id=account_id,
            payload_json=_build_audit_payload(payload),
        )
        return _service_error_response(error)
    entry = _dict_value(result.get("entry")) if isinstance(result, dict) else {}
    return build_envelope(
        status="ok",
        message="admin account credit adjustment applied",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="credit_ledger.adjustment",
                scope_kind="account",
                scope_id=account_id,
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Account {account_id} AI credit ledger received "
                    f"{entry.get('event_type') or payload.event_type} "
                    f"delta {entry.get('ai_credit_delta') or payload.ai_credit_delta}."
                ),
                account_id=account_id,
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.get("/admin/accounts/{account_id}/subscription")
async def get_admin_account_subscription(
    request: Request,
    account_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        account = await run_in_threadpool(
            _get_commercial_service(request).get_admin_account,
            account_id
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    subscriptions = _dict_list(account.get("subscriptions"))
    current = subscriptions[0] if subscriptions else None
    return build_envelope(
        status="ok",
        message="admin account subscription loaded",
        data={
            "account": account.get("account"),
            "current_subscription": current,
            "subscriptions": subscriptions,
        },
        revision="m6",
    )


@router.get("/admin/sites")
async def list_admin_sites(
    request: Request,
    status: str | None = Query(default=None),
    account_id: str | None = Query(default=None),
    subscription_status: str | None = Query(default=None),
    expires_before: datetime | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=500),
    usage_window_days: int = Query(default=7, ge=1, le=90),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_admin_sites,
            status=status,
            account_id=account_id,
            subscription_status=subscription_status,
            expires_before=expires_before,
            limit=limit,
            usage_window_days=usage_window_days,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin sites loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/sites/{site_id}")
async def get_admin_site(
    request: Request,
    site_id: str,
    runtime_recent_minutes: int = Query(default=60, ge=1, le=1440),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(_get_commercial_service(request).get_admin_site, site_id)
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    result["runtime_diagnostics"] = await run_in_threadpool(
        RuntimeService(
        services.settings.database_url
    ).get_runtime_diagnostics_summary,
        site_id=site_id,
        recent_minutes=runtime_recent_minutes,
    )
    result["runtime_operator_explanations"] = _build_runtime_explanations(
        _dict_value(result.get("runtime_diagnostics")),
        site_id=site_id,
        account_id=str(_dict_value(result.get("account")).get("account_id") or ""),
        subscription_id=str(_dict_value(result.get("subscription")).get("subscription_id") or ""),
    )
    related_account_id = str(_dict_value(result.get("account")).get("account_id") or "")
    related_subscription_id = str(
        _dict_value(result.get("subscription")).get("subscription_id") or ""
    )
    result["related_surfaces"] = {
        "account_href": f"/admin/accounts/{related_account_id}" if related_account_id else "",
        "subscription_href": (
            f"/admin/subscriptions/{related_subscription_id}" if related_subscription_id else ""
        ),
        "audit_href": f"/api/admin/audit-events?site_id={site_id}&limit=20",
    }
    result["commercial_follow_up"] = {
        "entitlement_summary": (
            "Use the linked plan and version snapshot as the current commercial "
            "entitlement boundary for this site."
        ),
        "budget_headroom_summary": (
            "Budget headroom should be read before widening runtime "
            "troubleshooting, because over-limit posture can be the real blocker."
        ),
        "runtime_gating_summary": (
            "If runtime posture is degraded or policy-gated, confirm whether "
            "subscription state, grace, or downgrade policy is already "
            "constraining this site."
        ),
        "next_operator_follow_up": (
            "Open the current customer subscription when commercial coverage is "
            "the blocker; stay on site detail when runtime posture is the blocker."
        ),
    }
    return build_envelope(
        status="ok",
        message="admin site loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/sites/{site_id}/operations/{operation_id}")
async def confirm_admin_site_operation(
    request: Request, site_id: str, operation_id: str,
    action: Literal["activate", "set", "clear", "reset"] = Query(),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).confirm_admin_site_operation,
        site_id=site_id, operation_id=operation_id, action=action,
        audit_context=_build_audit_context(request),
    )
    return build_envelope(
        status="ok", message="site operation confirmation", data=result, revision="m6"
    )


@router.patch("/admin/sites/{site_id}/relink-cooldown")
async def update_admin_site_relink_cooldown(
    request: Request,
    site_id: str,
    payload: SiteRelinkCooldownPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).update_site_relink_cooldown,
            site_id,
            action=payload.action,
            cooldown_until=payload.cooldown_until,
            reason=payload.reason,
            audit_context=_build_audit_context(request),
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="site relink cooldown updated",
        data=result,
        revision="site-relink-v1",
    )


@router.get("/admin/plans")
async def list_admin_plans(
    request: Request,
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).list_admin_plans,
            status=status,
            limit=limit,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin plans loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/plans/{plan_id}")
async def get_admin_plan(
    request: Request,
    plan_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(_get_commercial_service(request).get_admin_plan, plan_id)
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin plan loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/plans/{plan_id}/parameter-operations/{operation_id}")
async def confirm_admin_plan_parameters(
    request: Request, plan_id: str, operation_id: str,
    source_revision: str = Query(min_length=1, max_length=128),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).confirm_admin_plan_parameters,
        plan_id=plan_id, operation_id=operation_id, source_revision=source_revision,
        audit_context=_build_audit_context(request),
    )
    return build_envelope(
        status="ok", message="plan parameter operation confirmation", data=result, revision="m6"
    )


@router.patch("/admin/plans/{plan_id}")
async def update_admin_plan_parameters(
    request: Request,
    plan_id: str,
    payload: AdminPlanParametersPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    audit_context = _build_audit_context(request)
    try:
        result = await run_in_threadpool(
            _get_commercial_service(request).update_admin_plan_parameters,
            plan_id=plan_id,
            revision=payload.revision,
            monthly_included_points=payload.monthly_included_points,
            site_limit=payload.site_limit,
            max_vector_documents=payload.max_vector_documents,
            max_media_images=payload.max_media_images,
            max_cost_cny_per_period=payload.max_cost_cny_per_period,
            sales_price_cny=payload.sales_price_cny,
            max_active_runs=payload.max_active_runs,
            max_batch_items=payload.max_batch_items,
            grace_period_days=payload.grace_period_days,
            audit_context=audit_context,
        )
    except CommercialServiceError as error:
        return _service_error_response(error, request=request)
    return build_envelope(
        status="ok",
        message="admin plan parameters updated",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="plan_version.publish",
                scope_kind="plan_version",
                scope_id=str(result.get("plan_version_id") or ""),
                outcome="succeeded",
                audit_state="persisted",
                effective_summary=(
                    f"Plan {plan_id} structured parameters are now published. "
                    "Unexposed commercial policy fields were preserved."
                ),
                idempotency_key=audit_context.idempotency_key,
            ),
        ),
        revision="m6",
    )


@router.get("/admin/plugin-observability/history")
async def get_admin_plugin_history(
    request: Request,
    window_hours: int = Query(default=168, ge=1, le=2160),
    site_id: str = Query(default="", max_length=191),
    plugin_slug: str = Query(default="", max_length=64),
    event_kind: str = Query(default="", max_length=96),
    error_code: str | None = Query(default=None, max_length=128),
    event_category: Literal["all", "activity", "status"] = Query(default="all"),
    unassigned_site: bool = False,
    record_scope: Literal["all", "operational", "test"] = Query(default="operational"),
    status: Literal["all", "ok", "failed", "other"] = Query(default="all"),
    sort: Literal["latest", "failures"] = Query(default="latest"),
    view: Literal["groups", "events"] = Query(default="groups"),
    page: int = Query(default=1, ge=1, le=1000000),
    page_size: int = Query(default=20, ge=1, le=100),
    snapshot_at: datetime | None = None,
    snapshot_id: int | None = Query(default=None, ge=0),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = await run_in_threadpool(partial(
            get_plugin_event_history, get_cloud_services(request).settings.database_url,
            window_hours=window_hours, site_id=site_id, plugin_slug=plugin_slug,
            event_kind=event_kind, error_code=error_code, event_category=event_category,
            unassigned_site=unassigned_site, record_scope=record_scope, status=status, sort=sort,
            view=view, page=page, page_size=page_size, snapshot_at=snapshot_at,
            snapshot_id=snapshot_id,
        ))
    except ValueError:
        return JSONResponse(status_code=422, content={"detail": "Invalid history snapshot"})
    return build_envelope(
        status="ok", message="plugin event history loaded", data=result, revision="m6"
    )


@router.get("/admin/plugin-observability")
async def get_admin_plugin_observability(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=2160),
    site_id: str = Query(default=""),
    plugin_slug: str = Query(default=""),
    activity_category: Literal["all", "activity", "status"] = Query(default="all"),
    record_scope: Literal["all", "operational", "test"] = Query(default="all"),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    service = PluginObservabilityService(services.settings.database_url)
    result = service.get_admin_summary(
        window_hours=window_hours,
        site_id=site_id,
        plugin_slug=plugin_slug,
        record_scope=record_scope,
        activity_category=activity_category,
    )
    return build_envelope(
        status="ok",
        message="plugin observability admin summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/editor-adoption")
async def get_editor_adoption(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=720),
    site_id: str | None = Query(default=None, min_length=1, max_length=191),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    query = request.query_params
    if (set(query) - {"window_hours", "site_id"} or len(query.multi_items()) != len(query)
            or (site_id is not None and not site_id.strip())):
        return JSONResponse(status_code=422, content={"detail": "Invalid adoption filters"})
    service = EditorAssistQualityService(get_cloud_services(request).settings.database_url)
    result = await run_in_threadpool(
        service.adoption_counts, window_hours=window_hours, site_id=(site_id or "").strip(),
    )
    return build_envelope(status="ok", message="Editor adoption counts", data=result, revision="m1")


@router.get("/admin/editor-assist-quality")
async def get_admin_editor_assist_quality(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=2160),
    site_id: str = Query(default="", max_length=191),
    task_key: str = Query(default="", max_length=64),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        EditorAssistQualityService(services.settings.database_url).get_summary,
        window_hours=window_hours,
        site_id=site_id.strip(),
        task_key=task_key.strip(),
    )
    return build_envelope(
        status="ok",
        message="editor assist quality summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/media-observability")
async def get_admin_media_observability(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=2160),
    site_id: str = Query(default=""),
    target_format: str = Query(default=""),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    service = MediaDerivativeObservabilityService(
        services.settings.database_url,
        site_queued_limit=services.settings.media_derivative_site_queued_limit,
        site_running_limit=services.settings.media_derivative_site_running_limit,
        default_chunk_size=services.settings.media_derivative_batch_default_chunk_size,
    )
    result = service.get_summary(
        window_hours=window_hours,
        site_id=site_id.strip(),
        target_format=target_format.strip(),
    )
    result["workflow_metadata"] = get_workflow_metadata(MEDIA_DERIVATIVE_WORKFLOW_ID)
    return build_envelope(
        status="ok",
        message="media observability admin summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/vector-observability")
async def get_admin_vector_observability(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=2160),
    site_id: str = Query(default=""),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    service = SiteKnowledgeObservabilityService(services.settings.database_url)
    result = service.get_summary(
        window_hours=window_hours,
        site_id=site_id.strip(),
    )
    return build_envelope(
        status="ok",
        message="vector observability admin summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/agent-feedback")
async def get_admin_agent_feedback(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=168),
    site_id: str = Query(default=""),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    service = AgentFeedbackService(services.settings.database_url)
    result = service.get_summary(
        site_id=site_id.strip() or None,
        window_hours=window_hours,
    )
    result["read_only"] = True
    result["surface"] = "internal_admin_quality_feedback"
    result["boundary"] = {
        "production_mutation": False,
        "approval_truth": "wordpress_local",
        "preflight_truth": "wordpress_local",
        "final_write_truth": "wordpress_local",
        "control_plane": "wordpress_local",
    }
    return build_envelope(
        status="ok",
        message="agent feedback admin summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/agent-workflow-metadata")
async def get_admin_agent_workflow_metadata(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    return build_envelope(
        status="ok",
        message="agent workflow metadata projection loaded",
        data=get_agent_workflow_metadata_projection(),
        revision="m6",
    )


@router.get("/admin/service-settings")
async def get_admin_service_settings(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(ServiceSettingsAdminService(
        services.settings.database_url,
        services.settings,
    ).get_settings)
    return build_envelope(
        status="ok",
        message="service settings loaded",
        data=result,
        revision="m6",
    )


@router.patch("/admin/service-settings/provider-account-spend-budget")
async def update_admin_provider_account_spend_budget(
    request: Request,
    payload: ProviderAccountSpendBudgetPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(
            ServiceSettingsAdminService(
                services.settings.database_url,
                services.settings,
            ).save_provider_account_spend_budget,
            payload=payload.model_dump(mode="json", exclude_unset=True),
        )
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="provider_account_spend_budget",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="provider_account_spend_budget",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="provider account spend budget saved",
        data=result,
        revision="m6",
    )


@router.patch("/admin/service-settings/portal-public")
async def update_admin_portal_public_settings(
    request: Request,
    payload: PortalPublicServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_portal_public, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="portal_public",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="portal_public",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="portal public settings saved",
        data=result,
        revision="m6",
    )


@router.patch("/admin/service-settings/portal-registration")
async def update_admin_portal_registration_settings(
    request: Request,
    payload: PortalRegistrationServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_portal_registration, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="portal_registration",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="portal_registration",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="portal registration policy saved",
        data=result,
        revision="m6",
    )


@router.patch("/admin/service-settings/site-relink-policy")
async def update_admin_site_relink_policy_settings(
    request: Request,
    payload: SiteRelinkPolicyServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_site_relink_policy, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="site_relink_policy",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="site-relink-v1",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="site_relink_policy",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="site relink policy settings saved",
        data=result,
        revision="site-relink-v1",
    )


@router.patch("/admin/service-settings/media-recognition-policy")
async def update_admin_media_recognition_policy_settings(
    request: Request,
    payload: MediaRecognitionPolicyServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_media_recognition_policy, payload.model_dump(mode="json", exclude_none=True))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="media_recognition_policy",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="media-recognition-policy-v1",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="media_recognition_policy",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="media recognition policy settings saved",
        data=result,
        revision="media-recognition-policy-v1",
    )


@router.patch("/admin/service-settings/platform-preferences")
async def update_admin_platform_preferences_settings(
    request: Request,
    payload: PlatformPreferencesServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_platform_preferences, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="platform_preferences",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="platform-preferences-v1",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="platform_preferences",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="platform preferences saved",
        data=result,
        revision="platform-preferences-v1",
    )


@router.patch("/admin/service-settings/qq-login")
async def update_admin_qq_login_settings(
    request: Request,
    payload: QQLoginServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_qq_login, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="portal_qq_login",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="portal_qq_login",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="QQ login settings saved",
        data=result,
        revision="m6",
    )


@router.post("/admin/service-settings/qq-login/test")
async def test_admin_qq_login_settings(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(ServiceSettingsAdminService(
        services.settings.database_url,
        services.settings,
    ).test_qq_login)
    _record_service_setting_audit(
        request,
        event_kind="service_setting.test",
        outcome="succeeded" if result.get("status") == "ready" else "error",
        setting_id="portal_qq_login",
        result=result,
        error_code="" if result.get("status") == "ready" else "service_settings.qq_not_ready",
        message=str(result.get("message") or ""),
    )
    return build_envelope(
        status="ok",
        message="QQ login settings tested",
        data=result,
        revision="m6",
    )


@router.patch("/admin/service-settings/email")
async def update_admin_portal_email_settings(
    request: Request,
    payload: PortalEmailServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_email, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="portal_email",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="portal_email",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="portal email settings saved",
        data=result,
        revision="m6",
    )


@router.post("/admin/service-settings/email/test")
async def test_admin_portal_email_settings(
    request: Request,
    payload: ServiceSettingsEmailTestPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(
            ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).test_email,
            recipient_email=payload.recipient_email,
            project_name=services.settings.project_name,
        )
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.test",
            outcome="error",
            setting_id="portal_email",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.test",
        outcome="succeeded",
        setting_id="portal_email",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="portal email settings tested",
        data=result,
        revision="m6",
    )


@router.post("/admin/service-settings/email/preview")
async def preview_admin_portal_email_settings(
    request: Request,
    payload: ServiceSettingsEmailPreviewPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        ServiceSettingsAdminService(
        services.settings.database_url,
        services.settings,
    ).preview_email,
        preview_type=payload.preview_type,
        project_name=services.settings.project_name,
        locale=payload.locale,
        from_name=payload.from_name,
        from_email=payload.from_email,
    )
    return build_envelope(
        status="ok",
        message="portal email preview generated",
        data=result,
        revision="m6",
    )


@router.patch("/admin/service-settings/alipay-payment")
async def update_admin_alipay_payment_settings(
    request: Request,
    payload: AlipayPaymentServiceSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).save_alipay_payment, payload.model_dump(mode="json"))
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.save",
            outcome="error",
            setting_id="payment_alipay",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.save",
        outcome="succeeded",
        setting_id="payment_alipay",
        result=result,
    )
    return build_envelope(
        status="ok",
        message="Alipay payment settings saved",
        data=result,
        revision="m6",
    )


@router.post("/admin/service-settings/alipay-payment/test")
async def test_admin_alipay_payment_settings(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ServiceSettingsAdminService(
            services.settings.database_url,
            services.settings,
        ).test_alipay_payment)
    except ServiceSettingsAdminError as error:
        _record_service_setting_audit(
            request,
            event_kind="service_setting.test",
            outcome="error",
            setting_id="payment_alipay",
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    _record_service_setting_audit(
        request,
        event_kind="service_setting.test",
        outcome="succeeded" if result.get("status") == "ready" else "error",
        setting_id="payment_alipay",
        result=result,
        error_code="" if result.get("status") == "ready" else "service_settings.alipay_not_ready",
        message=str(result.get("message") or ""),
    )
    return build_envelope(
        status="ok",
        message="Alipay payment settings tested",
        data=result,
        revision="m6",
    )


@router.get("/admin/site-knowledge-vector-profile")
async def get_admin_site_knowledge_vector_profile(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(SiteKnowledgeVectorProfileAdminService(
        services.settings.database_url,
        services.settings,
    ).get_profile)
    return build_envelope(
        status="ok",
        message="Site Knowledge vector profile loaded",
        data=result,
        revision="m6",
    )


@router.put("/admin/site-knowledge-vector-profile")
async def update_admin_site_knowledge_vector_profile(
    request: Request,
    payload: SiteKnowledgeVectorProfilePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    credential_present = bool(str(payload.credential or "").strip())
    try:
        result = await run_in_threadpool(SiteKnowledgeVectorProfileAdminService(
            services.settings.database_url,
            services.settings,
        ).save_and_verify, payload.credential)
    except SiteKnowledgeVectorProfileAdminError as error:
        _record_site_knowledge_vector_profile_audit(
            request,
            outcome="error",
            credential_present=credential_present,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    audit_event = _record_site_knowledge_vector_profile_audit(
        request,
        outcome="succeeded",
        credential_present=credential_present,
        result=result,
    )
    return build_envelope(
        status="ok",
        message="Site Knowledge vector profile saved and verified",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="site_knowledge_vector_profile.save_and_verify",
                scope_kind="runtime_profile",
                scope_id=SITE_KNOWLEDGE_VECTOR_PROFILE_ID,
                outcome="succeeded",
                effective_summary=(
                    "Site Knowledge vector profile was saved and verified with 1024 dimensions."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.put("/admin/site-knowledge-vector-profile/vector-store")
async def update_admin_site_knowledge_vector_store(
    request: Request,
    payload: SiteKnowledgeVectorStorePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    token_present = bool(str(payload.token or "").strip())
    event_kind = "site_knowledge_vector_profile.vector_store.save_and_verify"
    try:
        result = await run_in_threadpool(SiteKnowledgeVectorProfileAdminService(
            services.settings.database_url,
            services.settings,
        ).save_and_verify_vector_store, payload.endpoint, payload.token)
    except SiteKnowledgeVectorProfileAdminError as error:
        _record_site_knowledge_vector_profile_audit(
            request,
            event_kind=event_kind,
            outcome="error",
            credential_present=token_present,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    audit_event = _record_site_knowledge_vector_profile_audit(
        request,
        event_kind=event_kind,
        outcome="succeeded",
        credential_present=token_present,
        result=result,
    )
    return build_envelope(
        status="ok",
        message="Site Knowledge vector store saved and verified",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind=event_kind,
                scope_kind="runtime_profile",
                scope_id=SITE_KNOWLEDGE_VECTOR_PROFILE_ID,
                outcome="succeeded",
                effective_summary=(
                    "Zilliz Cloud was verified for the fixed 1024-dimension COSINE profile."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.post("/admin/site-knowledge-vector-profile/index-rebuilds")
async def rebuild_admin_site_knowledge_vector_index(
    request: Request,
    payload: SiteKnowledgeIndexRebuildPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    del payload
    services = get_cloud_services(request)
    event_kind = "site_knowledge_vector_profile.index.rebuild"
    try:
        result = await run_in_threadpool(SiteKnowledgeVectorProfileAdminService(
            services.settings.database_url,
            services.settings,
        ).rebuild_index)
    except SiteKnowledgeVectorProfileAdminError as error:
        _record_site_knowledge_vector_profile_audit(
            request,
            event_kind=event_kind,
            outcome="error",
            credential_present=False,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    audit_event = _record_site_knowledge_vector_profile_audit(
        request,
        event_kind=event_kind,
        outcome="succeeded",
        credential_present=False,
        result=result,
    )
    awaiting_site_sync = (
        str(((result.get("validation") or {}).get("index") or {}).get("status") or "")
        == "awaiting_site_sync"
    )
    return build_envelope(
        status="ok",
        message=(
            "Site Knowledge automatic site refresh requested"
            if awaiting_site_sync
            else "Site Knowledge vector index rebuilt"
        ),
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind=event_kind,
                scope_kind="runtime_profile",
                scope_id=SITE_KNOWLEDGE_VECTOR_PROFILE_ID,
                outcome="succeeded",
                effective_summary=(
                    "Sites will automatically resend public content for the fixed vector space."
                    if awaiting_site_sync
                    else "Compatible Cloud index chunks were rebuilt in Zilliz Cloud."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.get("/admin/provider-connections")
async def list_admin_provider_connections(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(ProviderConnectionAdminService(
        services.settings.database_url,
        services.settings,
    ).list_connections)
    return build_envelope(
        status="ok",
        message="provider connections loaded",
        data=result,
        revision="m6",
    )


@router.post("/admin/provider-connections")
async def create_admin_provider_connection(
    request: Request,
    payload: ProviderConnectionPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).save_connection, payload.model_dump(mode="json"), operation="create")
    except ProviderConnectionAdminError as error:
        _record_provider_connection_audit(
            request,
            event_kind="provider_connection.save",
            outcome="error",
            scope_id=str(payload.connection_id or payload.provider_id or ""),
            request_payload=payload,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                data=error.details,
                revision="m6",
            ),
        )
    audit_event = _record_provider_connection_audit(
        request,
        event_kind="provider_connection.save",
        outcome="succeeded",
        scope_id=str(result.get("connection_id") or ""),
        request_payload=payload,
        result=result,
    )
    return build_envelope(
        status="ok",
        message="provider connection saved",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="provider_connection.save",
                scope_kind="provider_connection",
                scope_id=str(result.get("connection_id") or ""),
                outcome="succeeded",
                effective_summary=(
                    f"Provider connection {str(result.get('connection_id') or '')} was saved."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.patch("/admin/provider-connections/{connection_id}")
async def update_admin_provider_connection(
    request: Request,
    connection_id: str,
    payload: ProviderConnectionPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).save_connection, payload.model_dump(mode="json"), connection_id=connection_id,
            operation="update")
    except ProviderConnectionAdminError as error:
        _record_provider_connection_audit(
            request,
            event_kind="provider_connection.save",
            outcome="error",
            scope_id=connection_id,
            request_payload=payload,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                data=error.details,
                revision="m6",
            ),
        )
    audit_event = _record_provider_connection_audit(
        request,
        event_kind="provider_connection.save",
        outcome="succeeded",
        scope_id=str(result.get("connection_id") or connection_id),
        request_payload=payload,
        result=result,
    )
    return build_envelope(
        status="ok",
        message="provider connection saved",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="provider_connection.save",
                scope_kind="provider_connection",
                scope_id=str(result.get("connection_id") or connection_id),
                outcome="succeeded",
                effective_summary=(
                    "Provider connection "
                    f"{str(result.get('connection_id') or connection_id)} was saved."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.put("/admin/provider-connections/{connection_id}/text-price")
async def write_admin_provider_text_price(
    request: Request, connection_id: str, payload: ProviderTextPricePayload
) -> Any:
    return await _write_admin_provider_price(request, connection_id, payload)


@router.put("/admin/provider-connections/{connection_id}/image-price")
async def write_admin_provider_image_price(
    request: Request, connection_id: str, payload: ProviderImagePricePayload
) -> Any:
    return await _write_admin_provider_price(request, connection_id, payload)


async def _write_admin_provider_price(
    request: Request,
    connection_id: str,
    payload: ProviderTextPricePayload | ProviderImagePricePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    settings = get_cloud_services(request).settings
    service = CatalogService(settings.database_url, providers={}, settings=settings)
    image = isinstance(payload, ProviderImagePricePayload)
    kind = "image" if image else "text"
    prices = {"unit", "price_per_image"} if image else {"unit", *TEXT_PRICE_FIELDS}
    try:
        result = await run_in_threadpool(
            service.write_model_price_cny,
            connection_id=connection_id,
            capability="image_generation" if image else "text",
            price=payload.model_dump(include=prices, exclude_none=True),
            **payload.model_dump(exclude=prices),
        )
    except (CatalogPublishConflict, ValueError) as error:
        conflict = isinstance(error, CatalogPublishConflict)
        status = 409 if conflict else 422
        code = (
            error.error_code
            if isinstance(error, CatalogPublishConflict)
            else f"catalog.{kind}_price_invalid"
        )
        message = (
            "Reload the connection and verify the current model route"
            if conflict else f"Invalid CNY {kind} price"
        )
        _record_provider_connection_audit(
            request,
            event_kind=f"provider_connection.{kind}_price",
            outcome="error",
            scope_id=connection_id,
            error_code=code,
            message=message,
        )
        return JSONResponse(status_code=status, content=build_envelope(
            status="error", error_code=code, message=message, revision="m6",
        ))
    _record_provider_connection_audit(
        request,
        event_kind=f"provider_connection.{kind}_price",
        outcome="succeeded",
        scope_id=connection_id,
        result=result,
    )
    return build_envelope(
        status="ok",
        message=f"CNY {kind} price saved",
        data=result,
        revision=result["revision"],
    )


@router.post("/admin/provider-connections/preview-catalog")
async def preview_admin_provider_connection_catalog(
    request: Request,
    payload: ProviderConnectionPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).preview_catalog, payload.model_dump(mode="json"))
    except ProviderConnectionAdminError as error:
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    return build_envelope(
        status="ok",
        message="provider catalog preview loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/provider-connections/{connection_id}/delete-preflight")
async def preflight_admin_provider_connection_delete(
    request: Request,
    connection_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).get_delete_preflight, connection_id)
    except ProviderConnectionAdminError as error:
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m7",
            ),
        )
    return build_envelope(
        status="ok",
        message="provider connection deletion preflight loaded",
        data=result,
        revision="m7",
    )


@router.delete("/admin/provider-connections/{connection_id}")
async def delete_admin_provider_connection(
    request: Request,
    connection_id: str,
    payload: ProviderConnectionDeletePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(
            ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).delete_connection,
            connection_id,
            expected_updated_at=payload.expected_updated_at,
        )
    except ProviderConnectionAdminError as error:
        _record_provider_connection_audit(
            request,
            event_kind="provider_connection.delete",
            outcome="error",
            scope_id=connection_id,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m7",
            ),
        )
    audit_event = _record_provider_connection_audit(
        request,
        event_kind="provider_connection.delete",
        outcome="succeeded",
        scope_id=connection_id,
        result=result,
    )
    return build_envelope(
        status="ok",
        message="provider connection deleted",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="provider_connection.delete",
                scope_kind="provider_connection",
                scope_id=connection_id,
                outcome="succeeded",
                effective_summary=f"Provider connection {connection_id} was deleted.",
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m7",
    )


@router.post("/admin/provider-connections/{connection_id}/test")
async def test_admin_provider_connection(request: Request, connection_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).test_connection, connection_id)
    except ProviderConnectionAdminError as error:
        _record_provider_connection_audit(
            request,
            event_kind="provider_connection.test",
            outcome="error",
            scope_id=connection_id,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    audit_event = _record_provider_connection_audit(
        request,
        event_kind="provider_connection.test",
        outcome="succeeded" if result.get("ok") else "error",
        scope_id=connection_id,
        result=result,
        error_code=str(result.get("error_code") or ""),
        message=str(result.get("message") or ""),
    )
    return build_envelope(
        status="ok" if result.get("ok") else "error",
        error_code=(
            ""
            if result.get("ok")
            else str(result.get("error_code") or "provider_connection.test_failed")
        ),
        message=str(result.get("message") or "provider connection tested"),
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="provider_connection.test",
                scope_kind="provider_connection",
                scope_id=connection_id,
                outcome="succeeded" if result.get("ok") else "error",
                effective_summary=str(result.get("message") or "Provider connection was tested."),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.post("/admin/provider-connections/{connection_id}/approve-image-host")
async def approve_admin_provider_connection_image_host(
    request: Request,
    connection_id: str,
    payload: ProviderImageHostApprovalPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(
            ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        ).approve_detected_image_output_host,
            connection_id,
            evidence_run_id=payload.evidence_run_id,
            evidence_probe_id=payload.evidence_probe_id,
        )
    except ProviderConnectionAdminError as error:
        _record_provider_connection_audit(
            request,
            event_kind="provider_connection.image_host_approve",
            outcome="error",
            scope_id=connection_id,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    audit_event = _record_provider_connection_audit(
        request,
        event_kind="provider_connection.image_host_approve",
        outcome="succeeded",
        scope_id=connection_id,
        result=result,
    )
    return build_envelope(
        status="ok",
        message="provider image host approved",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="provider_connection.image_host_approve",
                scope_kind="provider_connection",
                scope_id=connection_id,
                outcome="succeeded",
                effective_summary=(
                    "Approved exact provider image host "
                    f"{str(result.get('approved_image_output_host') or '')}."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.post("/admin/provider-connections/{connection_id}/image-delivery-probes")
async def create_admin_provider_connection_image_delivery_probe(
    request: Request,
    connection_id: str,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        provider_connection_service = ProviderConnectionAdminService(
            services.settings.database_url,
            services.settings,
        )
        result = await run_in_threadpool(
            provider_connection_service.test_image_delivery,
            connection_id,
        )
    except ProviderConnectionAdminError as error:
        _record_provider_connection_audit(
            request,
            event_kind="provider_connection.image_delivery_probe",
            outcome="error",
            scope_id=connection_id,
            error_code=error.error_code,
            message=error.message,
        )
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    audit_event = _record_provider_connection_audit(
        request,
        event_kind="provider_connection.image_delivery_probe",
        outcome="succeeded",
        scope_id=connection_id,
        result=result,
    )
    return build_envelope(
        status="ok",
        message=str(result.get("message") or "provider image delivery probe completed"),
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="provider_connection.image_delivery_probe",
                scope_kind="provider_connection",
                scope_id=connection_id,
                outcome="succeeded",
                effective_summary=str(
                    result.get("message") or "Provider image delivery probe completed."
                ),
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


@router.get("/admin/model-references")
async def list_admin_model_references(
    request: Request,
    provider_id: str = "",
    model_ids: str = "",
    feature: str = "",
    include_deprecated: bool = True,
    search: str = "",
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        ModelReferenceService(services.settings.database_url).list_references,
        provider_id=provider_id,
        model_ids=[item.strip() for item in model_ids.split(",") if item.strip()],
        feature=feature,
        include_deprecated=include_deprecated,
        search=search,
        limit=limit,
        offset=offset,
    )
    return build_envelope(
        status="ok",
        message="model references loaded",
        data=result,
        revision="m6",
    )


@router.post("/admin/model-references/sync")
async def sync_admin_model_references(
    request: Request,
    payload: ModelReferenceSyncPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    try:
        result = await run_in_threadpool(
            ModelReferenceService(services.settings.database_url).sync_models_dev,
            payload=payload.payload,
        )
    except ModelReferenceError as error:
        return JSONResponse(
            status_code=error.status_code,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    return build_envelope(
        status="ok",
        message="model references synced",
        data=result,
        revision="m6",
    )


@router.get("/admin/ai-resources")
async def get_admin_ai_resources(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    return build_envelope(
        status="ok",
        message="AI resource projection loaded",
        data=build_admin_ai_resource_projection(
            services.settings,
            providers=resolve_live_provider_adapters(
                services.settings,
                base_providers=services.providers,
                include_enabled_connections=True,
            ),
            database_url=services.settings.database_url,
        ),
        revision="m6",
    )


@router.get("/admin/runtime-profiles")
async def get_admin_hosted_runtime_profiles(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    return build_envelope(
        status="ok",
        message="Hosted runtime profiles loaded",
        data=_build_hosted_runtime_profile_projection(services.settings.database_url),
        revision="m6",
    )


@router.post("/admin/runtime-profiles/capability-probe")
async def probe_admin_hosted_runtime_capability(
    request: Request,
    payload: HostedRuntimeCapabilityProbePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    with get_session(services.settings.database_url) as session:
        repository = CatalogRepository(session)
        instance = session.get(CatalogInstance, payload.instance_id)
        if instance is None:
            return JSONResponse(
                status_code=404,
                content=build_envelope(
                    status="error",
                    error_code="runtime_profiles.instance_not_found",
                    message="The selected runtime instance was not found.",
                    revision="m6",
                ),
            )
        if instance.endpoint_variant == "image_edits" and paused_runtime_feature(
            ability_name="", profile_id=WP_AI_CONNECTOR_IMAGE_EDITING_PROFILE_ID,
        ):
            return JSONResponse(
                status_code=409,
                content=build_envelope(
                    status="error", error_code="runtime.feature_paused",
                    message="WordPress image editing is temporarily paused.", revision="m6",
                ),
            )
        model = session.get(CatalogModel, instance.model_id)
        if model is None or not model_supports_execution_kind(model.feature, payload.capability):
            return JSONResponse(
                status_code=400,
                content=build_envelope(
                    status="error",
                    error_code="runtime_profiles.capability_mismatch",
                    message="The selected instance is not eligible for this capability.",
                    revision="m6",
                ),
            )
        if not _hosted_runtime_instance_is_routing_eligible(instance, model):
            return JSONResponse(
                status_code=400,
                content=build_envelope(
                    status="error",
                    error_code="runtime_profiles.instance_not_eligible",
                    message="The selected instance is not routing eligible.",
                    revision="m6",
                ),
            )
        connections = repository.list_enabled_provider_connections()
        provider_allowlist = provider_model_allowlist_from_connections(connections)
        if not provider_allowlist.allows(
            provider_id=instance.provider_id,
            model_id=instance.model_id,
        ):
            return JSONResponse(
                status_code=400,
                content=build_envelope(
                    status="error",
                    error_code="runtime_profiles.model_not_enabled",
                    message="The selected model is not enabled for its Provider.",
                    revision="m6",
                ),
            )
        provider = _get_catalog_service(request).providers.get(instance.provider_id)
        if provider is None:
            return JSONResponse(
                status_code=503,
                content=build_envelope(
                    status="error",
                    error_code="runtime_profiles.provider_unavailable",
                    message="The Provider is unavailable for capability verification.",
                    revision="m6",
                ),
            )
        provider_id = instance.provider_id
        model_id = instance.model_id
        endpoint_variant = instance.endpoint_variant
        image_connection_id = (
            str(getattr(provider, "provider_connection_id", "") or "")
            if payload.capability == "image_generation" and endpoint_variant != "image_edits"
            else ""
        )
        image_connection = (
            session.get(ProviderConnection, image_connection_id) if image_connection_id else None
        )
        image_connection_inputs = (
            _image_delivery_probe_verification_inputs(image_connection)
            if image_connection
            else None
        )
        existing_image_repair = (
            runtime_image_host_repair(image_connection) if image_connection else None
        )
        retrying_image_delivery = (
            existing_image_repair is not None
            and existing_image_repair["instance_id"] == payload.instance_id
        )

        def exact_adapter(rows: list[ProviderConnection]) -> bool:
            sources = execution_connections_by_provider(rows).get(provider_id, [])
            return len(sources) == 1 and adapter_matches_connection(
                provider, sources[0], provider_id
            )

        fingerprint = capability_route_fingerprint(
            capability=payload.capability, instance=instance,
            route_identities=provider_route_identities(connections),
        )
        if not fingerprint or (
            payload.capability in {"text", "vision"} and not exact_adapter(connections)
        ):
            return JSONResponse(
                status_code=409,
                content=build_envelope(
                    status="error", error_code="runtime_profiles.capability_probe_stale",
                    message="Check the enabled connection and refresh the model catalog first.",
                    revision="m6",
                ),
            )
        cached_evidence = repository.get_capability_evidence(
            instance_id=payload.instance_id,
            capability=payload.capability,
            route_fingerprint=fingerprint,
        )
        cached_evidence_data = (
            {
                "capability": cached_evidence.capability,
                "state": cached_evidence.state,
                "routing_eligible": True,
                "route_fingerprint": cached_evidence.route_fingerprint,
                "source": cached_evidence.source,
                "revision": cached_evidence.revision,
                "checked_at": (
                    cached_evidence.checked_at.isoformat()
                    if cached_evidence.checked_at
                    else ""
                ),
                "error_code": cached_evidence.error_code,
                "cache_hit": True,
            }
            if cached_evidence is not None
            and not retrying_image_delivery
            and capability_evidence_is_current(
                cached_evidence,
                route_fingerprint=fingerprint,
            )
            else None
        )

    if cached_evidence_data is not None:
        probe_audit = _record_capability_probe_audit(
            request,
            instance_id=payload.instance_id,
            capability=payload.capability,
            state="verified",
            route_fingerprint=fingerprint,
            error_code="",
        )
        cached_evidence_data["audit_event_id"] = (probe_audit or {}).get(
            "audit_event_id"
        )
        return build_envelope(
            status="ok",
            message="Current capability evidence reused.",
            data=cached_evidence_data,
            revision="m6",
        )

    probe_run_id = f"capability_probe_{uuid4().hex}"
    probe_kwargs: dict[str, Any] = {
        "provider": provider,
        "run_id": probe_run_id,
        "site_id": "admin-capability-probe",
        "model_id": model_id,
        "instance_id": payload.instance_id,
        "endpoint_variant": endpoint_variant,
        "trace_id": extract_trace_id(request.headers.get("traceparent", "")),
        "timeout_ms": payload.timeout_ms,
        "budget_database_url": services.settings.database_url,
    }
    probe_functions: dict[str, Callable[..., CapabilityProbeResult]] = {
        "text": probe_text_model,
        "vision": probe_vision,
        "embedding": probe_embedding,
        "image_generation": probe_image_generation,
        "audio_generation": probe_audio_generation,
    }
    probe_result = await run_in_threadpool(
        partial(probe_functions[payload.capability], **probe_kwargs)
    )
    checked_at = datetime.now(UTC)
    image_host_repair = None
    with get_session(services.settings.database_url) as session:
        repository = CatalogRepository(session)
        if payload.capability in {"text", "vision"}:
            current_connections = repository.list_enabled_provider_connections()
            current_instance = session.get(CatalogInstance, payload.instance_id)
            if (
                current_instance is None
                or not exact_adapter(current_connections)
                or current_instance.provider_id != provider_id
                or capability_route_fingerprint(
                    capability=payload.capability,
                    instance=current_instance,
                    route_identities=provider_route_identities(current_connections),
                ) != fingerprint
            ):
                return JSONResponse(
                    status_code=409,
                    content=build_envelope(
                        status="error",
                        error_code="runtime_profiles.capability_probe_stale",
                        message="The model route changed during verification. Verify it again.",
                        revision="m6",
                    ),
                )
        if image_connection_id:
            connection = session.get(ProviderConnection, image_connection_id, with_for_update=True)
            current_instance = session.get(CatalogInstance, payload.instance_id)
            if (
                connection is None
                or _image_delivery_probe_verification_inputs(connection) != image_connection_inputs
                or current_instance is None
                or (
                    current_instance.provider_id,
                    current_instance.model_id,
                    current_instance.endpoint_variant,
                )
                != (provider_id, model_id, endpoint_variant)
            ):
                return JSONResponse(
                    status_code=409,
                    content=build_envelope(
                        status="error",
                        error_code="provider_connection.image_delivery_probe_stale",
                        message="The image route changed during verification. Verify it again.",
                        revision="m6",
                    ),
                )
            image_host_repair = record_runtime_image_probe(
                connection,
                instance_id=payload.instance_id,
                provider_id=provider_id,
                model_id=model_id,
                probe_id=probe_run_id,
                detected_host=probe_result.detected_image_host,
                verified=probe_result.state == "verified",
                now=checked_at,
            )
        evidence = repository.upsert_capability_evidence(
            instance_id=payload.instance_id,
            capability=payload.capability,
            state=probe_result.state,
            route_fingerprint=fingerprint,
            source="provider_probe",
            revision=checked_at.isoformat(),
            checked_at=checked_at,
            error_code=probe_result.error_code,
            error_detail=probe_result.detail[:500] if probe_result.detail else None,
        )
        session.commit()

    probe_audit = _record_capability_probe_audit(
        request,
        instance_id=payload.instance_id,
        capability=payload.capability,
        state=probe_result.state,
        route_fingerprint=fingerprint,
        error_code=probe_result.error_code or "",
    )

    status_code = 400
    if probe_result.state == "verified":
        status_code = 200
    elif probe_result.detected_image_host and image_host_repair:
        status_code = 409
    return JSONResponse(
        status_code=status_code,
        content=build_envelope(
            status="ok" if probe_result.state == "verified" else "error",
            error_code=(
                "" if probe_result.state == "verified"
                else probe_result.error_code or "capability_probe.verification_failed"
            ),
            message=(
                "Capability verification succeeded."
                if probe_result.state == "verified"
                else "Capability verification did not succeed."
            ),
            data={
                "capability": evidence.capability,
                "state": evidence.state,
                "routing_eligible": evidence.state == "verified",
                "route_fingerprint": evidence.route_fingerprint,
                "source": evidence.source,
                "revision": evidence.revision,
                "checked_at": checked_at.isoformat(),
                "error_code": evidence.error_code,
                "cache_hit": False,
                "audit_event_id": (probe_audit or {}).get("audit_event_id"),
                **(
                    {"image_host_repair": image_host_repair}
                    if payload.capability == "image_generation"
                    else {}
                ),
            },
            revision="m6",
        ),
    )


@router.patch("/admin/runtime-profiles")
@router.put("/admin/runtime-profiles")
async def update_admin_hosted_runtime_profiles(
    request: Request,
    payload: HostedRuntimeProfileSettingsPayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    profiles, error_message = _validate_hosted_runtime_profile_payload(
        services.settings.database_url,
        payload,
        require_complete=request.method == "PUT",
    )
    if error_message:
        return JSONResponse(
            status_code=400,
            content=build_envelope(
                status="error",
                error_code="runtime_profiles.invalid_profile",
                message=error_message,
                revision="m6",
            ),
        )

    revision = f"{ADMIN_PROFILE_REVISION_PREFIX}{uuid4().hex}"
    with get_session(services.settings.database_url) as session:
        repository = CatalogRepository(session)
        for profile_payload in profiles:
            profile_id = profile_payload.profile_id.strip()
            spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID[profile_id]
            managed = {
                **spec.managed_policy_fields(),
                "routing_intent": spec.routing_intent,
                "operator_note": profile_payload.note.strip(),
            }
            repository.upsert_routing_profile(
                profile_id=profile_id,
                execution_kind=spec.execution_kind,
                default_policy_json={
                    "allow_fallback": profile_payload.allow_fallback,
                    "max_retries": profile_payload.max_retries,
                    "timeout_ms": profile_payload.timeout_ms,
                    **managed,
                    "tasks": list(spec.tasks),
                },
            )
            # Validation requires an empty receipt for technical-policy consumers.
            repository.upsert_routing_binding(
                profile_id=profile_id,
                candidate_instance_ids=profile_payload.candidate_instance_ids,
                selection_policy_json={"strategy": "ordered", **managed},
                revision=revision,
            )
        session.commit()

    audit_event = None
    try:
        audit_event = await run_in_threadpool(
            _get_commercial_service(request).record_service_audit_event,
            audit_context=_build_audit_context(request),
            event_kind="runtime_profiles.update",
            outcome="succeeded",
            scope_kind="runtime_profile_catalog",
            scope_id="wordpress_ai_connector",
            payload_json={
                "contract_version": payload.contract_version,
                "platform_kind": payload.platform_kind,
                "connector_id": payload.connector_id,
                "operation_contract_version": payload.operation_contract_version,
                "profile_ids": [profile.profile_id for profile in profiles],
                "revision": revision,
            },
        )
    except Exception:
        audit_event = None

    result = _build_hosted_runtime_profile_projection(services.settings.database_url)
    return build_envelope(
        status="ok",
        message="Hosted runtime profiles saved",
        data=_merge_receipt(
            result,
            _build_operator_receipt(
                event_kind="runtime_profiles.update",
                scope_kind="runtime_profile_catalog",
                scope_id="wordpress_ai_connector",
                outcome="succeeded",
                effective_summary="Hosted runtime profiles were updated.",
                audit_event=audit_event,
                audit_state="persisted" if audit_event else "unavailable",
            ),
        ),
        revision="m6",
    )


def _audio_workbench_service(request: Request) -> AudioWorkbenchService:
    services = get_cloud_services(request)
    return AudioWorkbenchService(
        services.settings.database_url,
        settings=services.settings,
        providers=services.providers,
        runtime_queue=services.runtime_queue,
        callback_dispatcher=services.callback_dispatcher,
    )


@router.post("/admin/audio-jobs")
async def create_admin_audio_job(
    request: Request,
    payload: AudioWorkbenchCreatePayload,
    background_tasks: BackgroundTasks,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    feature = paused_runtime_feature(ability_name=AUDIO_GENERATION_CLOUD_ABILITY)
    if feature:
        return JSONResponse(
            status_code=409,
            content=build_envelope(
                status="error",
                error_code="runtime.feature_paused",
                message=f"{feature} is temporarily paused",
                data={"feature": feature, "retryable": False},
                revision="m6",
            ),
        )
    service = _audio_workbench_service(request)
    try:
        result = service.create_job(payload.model_dump(mode="json"))
    except AudioWorkbenchError as error:
        return JSONResponse(
            status_code=400,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                data=error.to_payload(),
                revision="m6",
            ),
        )
    if str(result.get("status") or "") == "queued":
        background_tasks.add_task(service.process_one_queued_job)
    return build_envelope(
        status="ok",
        message="audio job created",
        data=result,
        revision="m6",
    )


@router.get("/admin/audio-jobs/recent")
async def list_admin_audio_jobs_recent(request: Request, limit: int = Query(default=10)) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = _audio_workbench_service(request).list_recent_jobs(limit=limit)
    return build_envelope(
        status="ok",
        message="recent audio jobs loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/audio-jobs/{run_id}")
async def get_admin_audio_job(request: Request, run_id: str) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        result = _audio_workbench_service(request).get_job(run_id)
    except RuntimeRunNotFoundError as error:
        return JSONResponse(
            status_code=404,
            content=build_envelope(
                status="error",
                error_code=error.error_code,
                message=error.message,
                revision="m6",
            ),
        )
    return build_envelope(
        status="ok",
        message="audio job loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/image-source-metrics")
async def get_admin_image_source_metrics(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=168),
    site_id: str = Query(default=""),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        ImageSourceMetricsService(services.settings.database_url).get_summary,
        site_id=site_id.strip() or None,
        window_hours=window_hours,
    )
    return build_envelope(
        status="ok",
        message="image source readonly metrics loaded",
        data=result,
        revision="m6",
    )


@router.post("/admin/plugin-observability/attention-state")
async def update_admin_plugin_observability_attention_state(
    request: Request,
    payload: PluginAttentionStatePayload,
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    service = PluginObservabilityService(services.settings.database_url)
    try:
        result = service.update_attention_state(
            attention_key=payload.attention_key.strip(),
            attention_code=payload.attention_code.strip(),
            action=payload.action.strip(),
            site_id=payload.site_id.strip(),
            plugin_slug=payload.plugin_slug.strip(),
            event_kind=payload.event_kind.strip(),
            error_code=payload.error_code.strip(),
            mute_hours=payload.mute_hours,
            operator_note=payload.note.strip(),
            actor_ref="internal",
        )
    except ValueError:
        return JSONResponse(
            status_code=422,
            content=build_envelope(
                status="error",
                error_code="plugin_observability.attention_action_invalid",
                message="invalid plugin observability attention action",
                trace_id=extract_trace_id(request.headers.get("traceparent", "")),
                revision="m6",
            ),
        )
    return build_envelope(
        status="ok",
        message="plugin observability attention state updated",
        data=result,
        revision="m6",
    )


@router.get("/audit-events")
async def list_service_audit_events(
    request: Request,
    event_id: int | None = Query(default=None, ge=1),
    site_id: str | None = Query(default=None, max_length=191),
    account_id: str | None = Query(default=None, max_length=191),
    event_kind: str | None = Query(default=None, max_length=64),
    outcome: str | None = Query(default=None, max_length=32),
    idempotency_key: str | None = Query(default=None, max_length=191),
    actor_ref: str | None = Query(default=None, max_length=191),
    scope_kind: str | None = Query(default=None, max_length=32),
    scope_id: str | None = Query(default=None, max_length=191),
    created_from: str | None = Query(
        default=None,
        max_length=40,
        pattern=RFC3339_TIMESTAMP_PATTERN,
    ),
    created_to: str | None = Query(
        default=None,
        max_length=40,
        pattern=RFC3339_TIMESTAMP_PATTERN,
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100000),
    include_payload: bool = Query(default=False),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    try:
        parsed_created_from = _parse_audit_rfc3339_filter(created_from)
        parsed_created_to = _parse_audit_rfc3339_filter(created_to)
    except ValueError:
        return JSONResponse(
            status_code=422,
            content=build_envelope(
                status="error",
                error_code="audit.time_invalid",
                message="audit time filters must be RFC3339 timestamps with a timezone",
                revision="m6",
            ),
        )
    if (
        parsed_created_from is not None
        and parsed_created_to is not None
        and parsed_created_from > parsed_created_to
    ):
        return JSONResponse(
            status_code=422,
            content=build_envelope(
                status="error",
                error_code="audit.time_range_invalid",
                message="created_from must be earlier than or equal to created_to",
                revision="m6",
            ),
        )
    result = await run_in_threadpool(
        _get_commercial_service(request).list_service_audit_events,
        event_id=event_id,
        site_id=site_id,
        account_id=account_id,
        event_kind=event_kind,
        outcome=outcome,
        idempotency_key=idempotency_key,
        actor_ref=actor_ref,
        scope_kind=scope_kind,
        scope_id=scope_id,
        created_from=parsed_created_from,
        created_to=parsed_created_to,
        limit=limit,
        offset=offset,
        include_payload=include_payload,
    )
    return build_envelope(
        status="ok",
        message="service audit events loaded",
        data=result,
        revision="m6",
    )


@router.get("/audit-events/summary")
async def summarize_service_audit_events(
    request: Request,
    site_id: str | None = Query(default=None),
    account_id: str | None = Query(default=None),
    window_minutes: int = Query(default=1440, ge=1, le=10080),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).summarize_service_audit_events,
        site_id=site_id,
        account_id=account_id,
        window_minutes=window_minutes,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="service audit summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/admin/runtime-profiles/capability-probes/summary")
async def summarize_admin_capability_probes(
    request: Request,
    window_minutes: int = Query(default=10080, ge=1, le=10080),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).summarize_capability_probe_events,
        window_minutes=window_minutes,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="Capability probe summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/ops/cadence")
async def get_ops_cadence_summary(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = build_cadence_summary(get_cloud_services(request).settings)
    return build_envelope(
        status="ok",
        message="ops cadence summary loaded",
        data=result,
        revision="m7",
    )


@router.get("/observability/summary")
async def get_observability_summary(
    request: Request,
    recent_minutes: int = Query(default=60, ge=1, le=1440),
    backlog_limit: int = Query(default=10, ge=1, le=50),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    ready_report = await services.get_ready_report()
    result = await run_in_threadpool(
        ObservabilityService(services.settings).build_summary,
        ready_report=ready_report,
        recent_minutes=recent_minutes,
        backlog_limit=backlog_limit,
    )
    return build_envelope(
        status="ok",
        message="observability summary loaded",
        data=result,
        revision="m1",
    )


@router.get("/commercial-decisions")
async def list_commercial_decision_events(
    request: Request,
    site_id: str | None = Query(default=None),
    decision: str | None = Query(default=None),
    request_kind: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).list_commercial_decision_events,
        site_id=site_id,
        decision=decision,
        request_kind=request_kind,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="commercial decision events loaded",
        data=result,
        revision="m6",
    )


@router.get("/commercial-decisions/summary")
async def summarize_commercial_decision_events(
    request: Request,
    site_id: str | None = Query(default=None),
    request_kind: str | None = Query(default=None),
    window_minutes: int = Query(default=1440, ge=1, le=10080),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    result = await run_in_threadpool(
        _get_commercial_service(request).summarize_commercial_decision_events,
        site_id=site_id,
        request_kind=request_kind,
        window_minutes=window_minutes,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="commercial decision summary loaded",
        data=result,
        revision="m6",
    )


@router.get("/runtime/diagnostics/summary")
async def get_runtime_diagnostics_summary(
    request: Request,
    site_id: str | None = Query(default=None),
    recent_minutes: int = Query(default=60, ge=1, le=1440),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    diagnostics = RuntimeDiagnosticsQueryService(
        database_url=services.settings.database_url,
        run_projector=RuntimeRunProjector(),
    )
    result = await run_in_threadpool(
        diagnostics.get_runtime_diagnostics_summary,
        site_id=site_id,
        recent_minutes=recent_minutes,
    )
    return build_envelope(
        status="ok",
        message="runtime diagnostics summary loaded",
        data=result,
        revision="m8",
    )


@router.get("/runtime/provider-evidence/summary")
async def get_provider_runtime_evidence_summary(
    request: Request,
    site_id: str | None = Query(default=None),
    provider_id: str | None = Query(default=None, min_length=1, max_length=64),
    model_id: str | None = Query(default=None, min_length=1, max_length=191),
    ability_name: str | None = Query(default=None, min_length=1, max_length=191),
    recent_minutes: int = Query(default=1440, ge=1, le=10080),
    lane_limit: int = Query(default=50, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).get_provider_runtime_evidence_summary,
        site_id=site_id,
        provider_id=provider_id,
        model_id=model_id,
        ability_name=ability_name,
        recent_minutes=recent_minutes,
        lane_limit=lane_limit,
    )
    return build_envelope(
        status="ok",
        message="provider runtime evidence summary loaded",
        data=result,
        revision="m1",
    )


@router.get("/runtime/diagnostics/nightly-inspection")
async def get_nightly_inspection_observability(
    request: Request,
    site_id: str | None = Query(default=None),
    recent_minutes: int = Query(default=1440, ge=1, le=10080),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(
        services.settings.database_url,
        settings=services.settings,
    ).get_nightly_inspection_observability,
        site_id=site_id,
        recent_minutes=recent_minutes,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="nightly inspection observability loaded",
        data=result,
        revision="m1",
    )


def _telemetry_window_error(
    request: Request, since: datetime | None, until: datetime | None,
) -> JSONResponse | None:
    # A lone since remains a lower bound inside the legacy rolling window.
    if until is None:
        return None
    if (
        "recent_minutes" in request.query_params
        or since is None
        or since.tzinfo is None
        or until.tzinfo is None
        or not since < until <= datetime.now(UTC)
        or since < datetime.now(UTC) - timedelta(days=DETAIL_DAYS)
        or until - since > timedelta(days=90)
    ):
        return JSONResponse(
            status_code=422,
            content={"detail": (
                "Use timezone-aware since < until <= now, max 90 days "
                "within the last 180 days, omit recent_minutes"
            )},
        )
    return None


@router.get("/admin/diagnostic-events")
async def get_diagnostic_events(
    request: Request,
    dataset: EventDataset,
    since: datetime,
    until: datetime,
    site_id: str | None = Query(default=None, min_length=1, max_length=191),
    after_id: int = Query(default=0, ge=0, le=2147483647),
    limit: int = Query(default=100, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    query = request.query_params
    if (
        set(query) - {"dataset", "site_id", "since", "until", "limit", "after_id"}
        or len(query.multi_items()) != len(query)
        or (site_id is not None and (not site_id.strip() or dataset == "health"))
    ):
        return JSONResponse(status_code=422, content={"detail": "Invalid diagnostic event filters"})
    error = _telemetry_window_error(request, since, until)
    if error is not None:
        return error
    data = await run_in_threadpool(
        event_page, get_cloud_services(request).settings.database_url,
        dataset=dataset, since=since.astimezone(UTC), until=until.astimezone(UTC),
        site_id=site_id, after_id=after_id, limit=limit,
    )
    return build_envelope(
        status="ok", message="Retained diagnostic events", data=data, revision="m1"
    )


@router.get("/admin/runtime-telemetry")
@router.get("/runtime/diagnostics/runtime-telemetry")
async def get_runtime_telemetry_diagnostics(
    request: Request,
    history_days: int | None = Query(default=None, ge=1, le=270),
    site_id: str | None = Query(default=None),
    capability: str | None = Query(default=None, max_length=191),
    recent_minutes: int = Query(default=60, ge=1, le=129600),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    window_error = _telemetry_window_error(request, since, until)
    if window_error is not None:
        return window_error
    services = get_cloud_services(request)
    if history_days is not None:
        if list(request.query_params.multi_items()) != [("history_days", str(history_days))]:
            return JSONResponse(
                status_code=422, content={"detail": "history_days must be used alone"}
            )
        history = await run_in_threadpool(
            UsageRollupService(services.settings.database_url).daily_history,
            history_days, services.settings.usage_rollup_retention_days,
        )
        return build_envelope(status="ok", message="UTC runtime days", data=history, revision="m1")
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).get_runtime_telemetry_diagnostics,
        cli_evidence=getattr(request.state, "internal_actor_kind", None) == "admin_cli_token",
        site_id=site_id,
        capability=capability,
        recent_minutes=recent_minutes,
        since=since,
        until=until,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="runtime telemetry diagnostics loaded",
        data=result,
        revision="m1",
    )


@router.get("/admin/runtime-telemetry/runs")
@router.get("/runtime/diagnostics/runtime-telemetry/runs")
async def get_runtime_run_evidence(
    request: Request,
    site_id: str | None = Query(default=None),
    run_id: str | None = Query(default=None, min_length=1, max_length=191),
    capability: str | None = Query(default=None, max_length=191),
    issue_code: str | None = Query(default=None, max_length=64),
    evidence_scope: Literal["affected", "context"] = Query(default="affected"),
    recent_minutes: int = Query(default=60, ge=1, le=129600),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=25, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    if run_id and not site_id:
        return JSONResponse(
            status_code=422, content={"detail": "site_id is required for exact run evidence"}
        )
    window_error = _telemetry_window_error(request, since, until)
    if window_error is not None:
        return window_error
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).get_runtime_run_evidence,
        site_id=site_id,
        run_id=run_id,
        capability=capability,
        issue_code=issue_code,
        evidence_scope=evidence_scope,
        recent_minutes=recent_minutes,
        since=since,
        until=until,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="runtime run evidence loaded",
        data=result,
        revision="m1",
    )


@router.get("/runtime/diagnostics/backlog")
async def get_runtime_backlog_diagnostics(
    request: Request,
    scope_kind: str = Query(default="site_id", pattern=RUNTIME_BACKLOG_SCOPE_KIND_PATTERN),
    site_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).get_runtime_backlog_diagnostics,
        scope_kind=scope_kind,
        site_id=site_id,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="runtime backlog diagnostics loaded",
        data=result,
        revision="m1",
    )


@router.get("/runtime/diagnostics/runs")
async def list_runtime_diagnostic_runs(
    request: Request,
    issue_kind: str = Query(
        default="callback_failed",
        pattern=RUNTIME_DIAGNOSTIC_ISSUE_KIND_PATTERN,
    ),
    site_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).list_runtime_diagnostic_runs,
        issue_kind=issue_kind,
        site_id=site_id,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="runtime diagnostic runs loaded",
        data=result,
        revision="m7",
    )


@router.get("/runtime/diagnostics/guard-events")
async def list_runtime_guard_events(
    request: Request,
    site_id: str | None = Query(default=None),
    scope_kind: str | None = Query(default=None),
    event_code: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).list_runtime_guard_events,
        site_id=site_id,
        scope_kind=scope_kind,
        event_code=event_code,
        limit=limit,
    )
    return build_envelope(
        status="ok",
        message="runtime guard events loaded",
        data=result,
        revision="m6",
    )


@router.get("/runtime/diagnostics/abuse-guard")
async def get_runtime_abuse_guard_diagnostics(
    request: Request,
    window_seconds: int = Query(default=60, ge=1, le=3600),
    cooldown_window_seconds: int = Query(default=1800, ge=60, le=86400),
    limit_per_scope: int = Query(default=10, ge=1, le=50),
) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=False)
    if auth is not None:
        return auth
    services = get_cloud_services(request)
    result = await run_in_threadpool(
        RuntimeService(services.settings.database_url).get_abuse_guard_diagnostics,
        window_seconds=window_seconds,
        cooldown_window_seconds=cooldown_window_seconds,
        limit_per_scope=limit_per_scope,
        public_post_site_limit=services.settings.public_post_max_requests_per_window,
        public_post_key_limit=services.settings.public_post_max_requests_per_key_window,
        public_post_ip_limit=services.settings.public_post_max_requests_per_ip_window,
        public_guard_site_cooldown_limit=(
            services.settings.public_guard_max_reject_events_per_site_window
        ),
        public_guard_key_cooldown_limit=(
            services.settings.public_guard_max_reject_events_per_key_window
        ),
        public_guard_ip_cooldown_limit=(
            services.settings.public_guard_max_reject_events_per_ip_window
        ),
        internal_post_token_limit=services.settings.internal_post_max_requests_per_window,
        internal_post_ip_limit=services.settings.internal_post_max_requests_per_ip_window,
        internal_guard_token_cooldown_limit=(
            services.settings.internal_guard_max_reject_events_per_token_window
        ),
        internal_guard_ip_cooldown_limit=(
            services.settings.internal_guard_max_reject_events_per_ip_window
        ),
    )
    return build_envelope(
        status="ok",
        message="runtime abuse guard diagnostics loaded",
        data=result,
        revision="m7",
    )


@router.post("/runtime/retention/cleanup")
async def cleanup_runtime_retention(request: Request) -> Any:
    auth = await authorize_internal_request(request, require_idempotency=True)
    if auth is not None:
        return auth

    audit_context = _build_audit_context(request)
    try:
        services = get_cloud_services(request)
        runtime_service = RuntimeService(
            services.settings.database_url,
            settings=services.settings,
        )
        purged = runtime_service.cleanup_expired_run_results()
        remaining_due_runs = runtime_service.count_expired_run_results()
        await run_in_threadpool(
            _get_commercial_service(request).record_service_audit_event,
            audit_context=audit_context,
            event_kind="runtime.retention_cleanup",
            outcome="succeeded",
            scope_kind="runtime",
            scope_id="retention_cleanup",
            payload_json={
                "purged_runs": purged,
                "retention_batch_limit": services.settings.retention_cleanup_batch_size,
                "retention_remaining_due_runs": remaining_due_runs,
                "retention_partial": remaining_due_runs > 0,
            },
        )
    except Exception as error:
        await run_in_threadpool(
            _get_commercial_service(request).record_service_audit_event,
            audit_context=audit_context,
            event_kind="runtime.retention_cleanup",
            outcome="error",
            scope_kind="runtime",
            scope_id="retention_cleanup",
            payload_json={"message": str(error)},
        )
        return JSONResponse(
            status_code=500,
            content=build_envelope(
                status="error",
                error_code="service.retention_cleanup_failed",
                message="runtime retention cleanup failed",
                revision="m6",
            ),
        )

    return build_envelope(
        status="ok",
        message="runtime retention cleanup completed",
        data={
            "purged_runs": purged,
            "retention_batch_limit": services.settings.retention_cleanup_batch_size,
            "retention_remaining_due_runs": remaining_due_runs,
            "retention_partial": remaining_due_runs > 0,
        },
        revision="m6",
    )
