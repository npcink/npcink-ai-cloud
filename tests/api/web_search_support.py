"""Synthetic operator quotes; no live settings or secrets."""

from app.core.config import Settings
from app.core.db import get_session
from app.core.models import ServiceSetting
from app.domain.provider_connections.service import ProviderConnectionAdminService
from app.domain.service_settings import ServiceSettingsAdminService


def seed_deepseek(settings: Settings, credential: str = "synthetic-search-only") -> None:
    ProviderConnectionAdminService(settings.database_url, settings).save_connection({
        "connection_id": "model_account", "provider_id": "deepseek",
        "provider_type": "openai_compatible", "display_name": "DeepSeek",
        "enabled": True, "base_url": "https://api.deepseek.com/v1",
        "credential": credential,
    })


def seed_search(settings: Settings, mode: str = "ok") -> None:
    admin = ProviderConnectionAdminService(settings.database_url, settings)
    seed_deepseek(settings)
    for key, origin in (
        ("deepseek_search", "https://api.deepseek.com"),
        ("zhihu", "https://developer.zhihu.com"),
    ):
        quote = {
            "unit": "CNY/query",
            "amount": 0 if mode == "free" else 0.003,
            "provider_id": key,
            "base_url": origin,
        }
        config = (
            {"query_price_cny": quote}
            if key == "deepseek_search"
            else {
                "query_prices_cny": {
                    "zhihu_search": quote,
                    "zhihu_hot_list": {**quote, "amount": 0.007},
                }
            }
        )
        if key == "deepseek_search" and mode.startswith("page"):
            config["page_price_cny"] = {
                **quote,
                "unit": "CNY/page",
                "amount": 0 if mode == "page_free" else 0.006,
            }
        admin.save_connection(
            {
                "connection_id": f"search_{key}",
                "provider_id": key,
                "display_name": key,
                "provider_type": "web_search_provider",
                "enabled": mode != "disabled",
                "base_url": origin,
                "credential": "synthetic-search-only" if key == "zhihu" else None,
                "capability_ids": ["web_search"],
                "runtime_profile_ids": ["web-search.managed"],
                "config": {} if mode == "unpriced" else config,
            },
            operation="create",
        )
    mode = mode.removeprefix("page_")
    limits = {
        "daily_cny": 0.001 if mode == "day" else 1,
        "monthly_cny": 0.001 if mode == "month" else 2,
    }
    if mode not in {"usd", "off", "missing", "legacy-parent"}:
        ServiceSettingsAdminService(
            settings.database_url, settings
        ).save_provider_account_spend_budget(
            {
                "expected_revision": None,
                "providers": [
                    {"provider_id": key, **limits} for key in ("deepseek", "zhihu")
                ],
            }
        )
        return
    # Simulate damaged or legacy rows which the current settings API does not write.
    if mode == "usd":
        limits = {"daily_usd": 1, "monthly_usd": 1}
    with get_session(settings.database_url) as session:
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=mode != "off",
                status="ready",
                config_json={
                    "require_provider_configuration": False,
                    "providers": {}
                    if mode == "missing"
                    else {
                        "deepseek": limits,
                        "zhihu": limits,
                    },
                },
            )
        )
        session.commit()
