"""Admin-safe service-setting projections; no database, decryption or external I/O."""

from __future__ import annotations

from datetime import UTC
from typing import Any

from app.core.models import ServiceSetting
from app.domain.commercial.currency import SERVICE_SETTING_ACCOUNTING_FX, resolve_accounting_fx_rate
from app.domain.portal_registration import (
    SERVICE_SETTING_PORTAL_REGISTRATION,
    normalize_registration_policy,
    registration_policy,
)
from app.domain.runtime.provider_budget import (
    DEFAULT_WARNING_RATIO,
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    ProviderBudgetService,
)
from app.domain.runtime.provider_budget_policy import (
    cny_budget_policy_view,
    invalid_native_budget_container,
)
from app.domain.service_settings_values import (
    DEFAULT_SITE_RELINK_COOLDOWN_DAYS,
    SERVICE_SETTING_KIND_COMMERCIAL,
    SERVICE_SETTING_KIND_PORTAL,
    SERVICE_SETTING_KIND_RUNTIME,
    SERVICE_SETTING_MEDIA_RECOGNITION_POLICY,
    SERVICE_SETTING_PLATFORM_PREFERENCES,
    SERVICE_SETTING_SITE_RELINK_POLICY,
    STATUS_DISABLED,
    STATUS_ERROR,
    STATUS_MISSING_CONFIG,
    STATUS_READY,
    _dict,
    _string,
    media_recognition_config,
    platform_timezone,
)


def serialize(row: ServiceSetting | None, *, setting_id: str = "") -> dict[str, Any]:
    if row is None:
        return {
            "setting_id": setting_id,
            "setting_kind": SERVICE_SETTING_KIND_PORTAL,
            "enabled": False,
            "configured": False,
            "status": STATUS_MISSING_CONFIG,
            "config": {},
            "secrets": {},
            "last_tested_at": "",
            "last_error_code": "",
            "last_error_message": "",
            "credential_value_exposure": "none",
        }
    secrets = _dict(row.secret_ciphertext_json)
    secret_status = {
        key: {
            "configured": bool(_string(value)),
            "display": "configured" if value else "missing",
        }
        for key, value in secrets.items()
    }
    return {
        "setting_id": row.setting_id,
        "setting_kind": row.setting_kind,
        "enabled": bool(row.enabled),
        "configured": row.status == STATUS_READY,
        "status": row.status,
        "config": _public_config(_dict(row.config_json)),
        "secrets": secret_status,
        "last_tested_at": row.last_tested_at.isoformat() if row.last_tested_at else "",
        "last_error_code": row.last_error_code or "",
        "last_error_message": row.last_error_message or "",
        "credential_value_exposure": "none",
    }


def serialize_portal_registration(row: ServiceSetting | None) -> dict[str, Any]:
    result = serialize(row, setting_id=SERVICE_SETTING_PORTAL_REGISTRATION)
    result.update(
        enabled=True,
        configured=True,
        status=STATUS_READY,
        config=registration_policy(row),
    )
    if row is not None:
        try:
            if not row.enabled:
                raise ValueError("disabled registration policy")
            normalize_registration_policy(row.config_json or {})
        except (ValueError, TypeError, AttributeError):
            result.update(
                configured=False,
                status=STATUS_ERROR,
                last_error_code="service_settings.portal_registration_invalid",
                last_error_message="Registration policy is invalid; new accounts are blocked.",
            )
    return result


def serialize_site_relink_policy(
    row: ServiceSetting | None,
) -> dict[str, Any]:
    if row is None:
        return {
            "setting_id": SERVICE_SETTING_SITE_RELINK_POLICY,
            "setting_kind": SERVICE_SETTING_KIND_COMMERCIAL,
            "enabled": True,
            "configured": True,
            "status": STATUS_READY,
            "config": {
                "cooldown_days": DEFAULT_SITE_RELINK_COOLDOWN_DAYS,
            },
            "secrets": {},
            "last_tested_at": "",
            "last_error_code": "",
            "last_error_message": "",
            "credential_value_exposure": "none",
        }
    return serialize(row)


def serialize_accounting_fx(
    row: ServiceSetting | None,
) -> dict[str, Any]:
    rate = resolve_accounting_fx_rate(row.config_json if row is not None and row.enabled else None)
    return {
        "setting_id": SERVICE_SETTING_ACCOUNTING_FX,
        "setting_kind": SERVICE_SETTING_KIND_COMMERCIAL,
        "enabled": True,
        "configured": not rate.is_fallback,
        "status": STATUS_READY if not rate.is_fallback else STATUS_MISSING_CONFIG,
        "config": rate.as_dict(),
        "secrets": {},
        "last_tested_at": "",
        "last_error_code": "",
        "last_error_message": "",
        "credential_value_exposure": "none",
    }


def serialize_media_recognition_policy(
    row: ServiceSetting | None,
) -> dict[str, Any]:
    if row is not None:
        serialized = serialize(row)
        serialized["config"] = media_recognition_config(row.config_json)
        return serialized
    return {
        "setting_id": SERVICE_SETTING_MEDIA_RECOGNITION_POLICY,
        "setting_kind": SERVICE_SETTING_KIND_RUNTIME,
        "enabled": False,
        "configured": False,
        "status": STATUS_DISABLED,
        "config": media_recognition_config(None),
        "secrets": {},
        "last_tested_at": "",
        "last_error_code": "",
        "last_error_message": "",
        "credential_value_exposure": "none",
    }


def serialize_platform_preferences(
    row: ServiceSetting | None,
) -> dict[str, Any]:
    timezone_name = platform_timezone(row.config_json if row is not None else None)
    return {
        "setting_id": SERVICE_SETTING_PLATFORM_PREFERENCES,
        "setting_kind": SERVICE_SETTING_KIND_RUNTIME,
        "enabled": True,
        "configured": row is not None and row.status == STATUS_READY,
        "status": STATUS_READY if row is not None else STATUS_MISSING_CONFIG,
        "config": {"timezone": timezone_name},
        "secrets": {},
        "last_tested_at": "",
        "last_error_code": "",
        "last_error_message": "",
        "credential_value_exposure": "none",
    }


def serialize_provider_account_spend_budget(
    row: ServiceSetting | None,
) -> dict[str, Any]:
    """Expose the operator budget policy without exposing provider credentials."""
    if row is None:
        return {
            **serialize(None, setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET),
            "setting_kind": SERVICE_SETTING_KIND_RUNTIME,
            "status": STATUS_DISABLED,
            "revision": None,
            "config": {"warning_ratio": DEFAULT_WARNING_RATIO, "providers": []},
        }

    raw_config = _dict(row.config_json)
    providers = [
        {
            "provider_id": provider_id,
            **(cny_budget_policy_view(policy) or {"status": "missing_config"}),
        }
        for provider_id, policy in sorted(_dict(raw_config.get("providers")).items())
    ]
    serialized = {
        **serialize(row),
        "revision": provider_budget_revision(row),
        "config": {
            "warning_ratio": ProviderBudgetService.warning_ratio(raw_config),
            "providers": providers,
        },
    }
    if row.enabled and (not providers or any(
        item["status"] != "ready" for item in providers
    ) or invalid_native_budget_container(row.config_json)):
        serialized["configured"] = False
        serialized["status"] = STATUS_MISSING_CONFIG
    return serialized


def provider_budget_revision(row: ServiceSetting | None) -> str | None:
    if row is None:
        return None
    stamp = row.updated_at
    return (stamp.astimezone(UTC) if stamp.tzinfo else stamp.replace(tzinfo=UTC)).isoformat()


def _public_config(config: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in config.items()
        if "password" not in key and "secret" not in key and "token" not in key
    }


def _boundary() -> dict[str, Any]:
    return {
        "surface": "cloud_service_settings",
        "cloud_owns": [
            "portal_login_provider_config",
            "portal_email_delivery_config",
            "payment_gateway_config",
            "site_account_relink_policy",
            "platform_runtime_preferences",
            "media_recognition_runtime_policy",
        ],
        "wordpress_control_plane": False,
        "ability_registry_truth": "wordpress_local",
        "workflow_registry_truth": "wordpress_local",
        "credential_value_exposure": "none",
        "env_fallback": "disabled",
    }
