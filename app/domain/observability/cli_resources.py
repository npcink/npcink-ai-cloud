"""Bounded fields from existing Admin reads. Never forward an Admin response wholesale."""

import re
from datetime import UTC, datetime
from typing import Any, Literal

from app.domain.catalog.pricing import IMAGE_PRICE_CNY, TEXT_PRICE_CNY, TEXT_PRICE_FIELDS
from app.domain.commercial.currency import source_query_price
from app.domain.hosted_model_defaults import runtime_candidate_source_profile_id
from app.domain.model_capabilities.contracts import CAPABILITY_EVIDENCE_STATES, MODEL_CAPABILITIES
from app.domain.provider_connections.model_identity import resolve_catalog_model_id
from app.domain.runtime.provider_budget_policy import budget_account_provider_id
from app.domain.web_search.service import search_price

ResourceDataset = Literal["providers", "models", "profiles"]
Row = dict[str, Any]


def _id(value: object) -> str | None:
    # Catalog IDs can contain namespaces; URLs, query strings and free text are not IDs.
    if (
        isinstance(value, str)
        and re.fullmatch(r"[\w][\w./:+-]{0,190}", value)
        and "://" not in value
    ):
        return value
    return None


def _ids(row: Row, *keys: str) -> Row:
    return {key: _id(row.get(key)) for key in keys}


def _provider(row: Row) -> Row:
    result = _ids(
        row,
        "connection_id",
        "provider_id",
        "provider_type",
        "source_role",
        "status",
        "verification_status",
    )
    provider = row["provider_id"]
    handoff = row.get("catalog_handoff")
    result.update(
        enabled=row["enabled"],
        budget_provider_id=_id(budget_account_provider_id(provider)),
        capability_ids=[_id(i) for i in row["capability_ids"]],
        model_ids=[_id(i) for i in row["model_ids"]],
        catalog_model_ids=[
            _id(resolve_catalog_model_id(i, row["model_namespace_prefix"]))
            for i in row["model_ids"]
        ],
        last_tested_at=row["last_tested_at"],
        last_sync_at=row["last_sync_at"],
        updated_at=row["updated_at"],
        catalog_state=handoff["state"] if handoff else None,
        configurable_model_count=handoff["configurable_model_count"] if handoff else None,
    )
    if row["kind"] in {"image_source_provider", "web_search_provider"}:
        result.update(
            runtime_effective=row["runtime_effective"],
            runtime_effective_reason=row["runtime_effective_reason"],
        )
        if row["kind"] == "image_source_provider":
            amount = source_query_price(row["config"], provider, row["base_url"])
            result["source_prices"] = [
                {"source": _id(provider), "unit": "CNY/query", "amount": amount}
            ]
        else:
            result["source_prices"] = [
                {
                    "source": _id(source),
                    "unit": "CNY/page" if source == "deepseek_fetch" else "CNY/query",
                    "amount": search_price(row["config"], provider, source, row["base_url"]),
                }
                for source in row.get("priced_search_sources", [])
            ]
    return result


def _blocked(row: Row) -> Row:
    return _ids(row, "instance_id", "provider_id", "model_id", "reason")


def _instance(row: Row) -> Row:
    result = _ids(
        row,
        "instance_id",
        "provider_id",
        "model_id",
        "model_feature",
        "endpoint_variant",
        "health_status",
        "health_observation",
        "model_status",
    )
    result["capability_evidence"] = {
        key: {"state": proof["state"], "checked_at": proof["checked_at"]}
        for key, proof in row["capability_evidence"].items()
        if key in MODEL_CAPABILITIES and proof["state"] in CAPABILITY_EVIDENCE_STATES
    }
    for key in (TEXT_PRICE_CNY, IMAGE_PRICE_CNY):
        price = row.get(key)
        if price is None:
            continue
        view = {field: price[field] for field in ("status", "unit", "is_free")}
        if key == TEXT_PRICE_CNY:
            view["rates"] = {field: price["rates"].get(field) for field in TEXT_PRICE_FIELDS}
        else:
            view["price_per_image"] = price["price_per_image"]
        result[key] = view
    return result


def _profile(row: Row) -> Row:
    result = _ids(row, "profile_id", "execution_kind", "availability_state", "status", "revision")
    result["source_profile_id"] = runtime_candidate_source_profile_id(row["profile_id"])
    for key in ("timeout_ms", "max_retries", "allow_fallback", "updated_at"):
        result[key] = row[key]
    for key in ("configured_candidate_instance_ids", "candidate_instance_ids"):
        result[key] = [_id(i) for i in row[key]]
    result["blocked_candidates"] = [_blocked(item) for item in row["blocked_candidates"]]
    return result


def resource_view(dataset: ResourceDataset, projection: Row) -> Row:
    if dataset == "providers":
        items = [_provider(row) for row in projection["connections"]]
    elif dataset == "models":
        items = [
            _instance(row) for group in projection["available_instances"].values() for row in group
        ]
        items.extend(_blocked(row) for row in projection["unavailable_models"])
    elif dataset == "profiles":
        items = [_profile(row) for row in projection["profiles"]]
    else:
        raise ValueError("unsupported resource dataset")
    return {
        "dataset": dataset,
        "generated_at": datetime.now(UTC).isoformat(),
        "items": items,
        "scope": "admin_configuration",
        "dispatch_guaranteed": False,
    }
