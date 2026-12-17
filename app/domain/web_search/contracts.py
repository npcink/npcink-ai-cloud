from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

ZHIHU_SOURCES = {"zhihu_research": "zhihu_search", "zhihu_hot_topics": "zhihu_hot_list"}
PRODUCT_QUERY_LIMIT = 128  # Product boundary, not the upstream query limit.
WEB_SEARCH_ABILITY = "npcink-cloud/web-search"
WEB_SEARCH_ABILITIES = frozenset({WEB_SEARCH_ABILITY})
WEB_SEARCH_CONTRACT = "web_search.v1"
SEARCH_EVIDENCE_PACK_CONTRACT = "search_evidence_pack.v1"
SOURCE_EVIDENCE_CONTRACT = "source_evidence.v1"
TOPIC_CANDIDATE_CONTRACT = "topic_candidate.v1"
GROUNDED_ANSWER_CONTRACT = "grounded_answer.v1"
SOURCE_EXTRACTION_PREVIEW_CONTRACT = "source_extraction_preview.v1"
ATOMIC_OUTPUT_CONTRACTS = frozenset(
    {
        SOURCE_EVIDENCE_CONTRACT,
        TOPIC_CANDIDATE_CONTRACT,
        GROUNDED_ANSWER_CONTRACT,
    }
)
WEB_SEARCH_PROFILE_ID = "web-search.managed"
WEB_SEARCH_EXECUTION_KIND = "web_search"
WEB_SEARCH_ABILITY_FAMILY = "knowledge"
WEB_SEARCH_DATA_CLASSIFICATION = "public"

ALLOWED_WEB_SEARCH_INTENTS = frozenset(
    {
        "general_research",
        "article_background",
        "fact_check",
        "news",
        "writing_context",
        "competitor_research",
        "pricing_snapshot",
        "product_comparison",
        "source_discovery",
        "external_links",
        "zhihu_research",
        "zhihu_hot_topics",
    }
)

FORBIDDEN_WEB_SEARCH_KEYS = frozenset(
    {
        "api_key",
        "apply_policy",
        "callback_secret",
        "cloud_secret",
        "confirm_token",
        "direct_publish",
        "direct_wordpress_write",
        "final_write_policy",
        "final_write_target",
        "headers",
        "provider_key",
        "provider_secret",
        "publish",
        "secret",
        "set_post_content",
        "update_post",
        "wordpress_password",
        "wordpress_secret",
        "wordpress_write_policy",
        "wordpress_write_target",
        "write_confirmed",
        "write_control",
        "write_controls",
    }
)


class WebSearchContractViolation(ValueError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def validate_web_search_runtime_contract(
    *,
    ability_name: str,
    contract_version: str,
    input_payload: dict[str, Any],
) -> tuple[str, str, str, str]:
    if ability_name not in WEB_SEARCH_ABILITIES:
        raise WebSearchContractViolation(
            "web_search.unknown_ability",
            "web search ability_name is not supported",
        )
    if contract_version != WEB_SEARCH_CONTRACT:
        raise WebSearchContractViolation(
            "web_search.contract_mismatch",
            "web search contract_version does not match ability_name",
        )
    if not isinstance(input_payload, dict):
        raise WebSearchContractViolation(
            "web_search.invalid_input",
            "web search input must be an object",
        )
    if str(input_payload.get("contract_version") or contract_version) != WEB_SEARCH_CONTRACT:
        raise WebSearchContractViolation(
            "web_search.input_contract_mismatch",
            "web search input contract_version does not match runtime contract",
        )
    if str(input_payload.get("write_posture") or "") != "suggestion_only":
        raise WebSearchContractViolation(
            "web_search.write_posture_required",
            "web search input must use suggestion_only write_posture",
        )
    forbidden_path = find_forbidden_web_search_field(input_payload)
    if forbidden_path:
        raise WebSearchContractViolation(
            "web_search.write_or_secret_field_forbidden",
            "web search input may not include provider secret or write/control "
            f"field '{forbidden_path}'",
        )
    if str(input_payload.get("intent") or "").strip() == "source_extraction_preview":
        source_url = validate_public_source_url(input_payload.get("source_url"))
        if validate_public_source_url(input_payload.get("query")) != source_url:
            raise WebSearchContractViolation(
                "web_search.source_query_mismatch", "Preview requires one identical URL",
            )
        count = input_payload.get("max_results", 1)
        if (
            type(count) is not int
            or count != 1
            or input_payload.get("provider", "auto") not in ("auto", "deepseek_search")
            or "source_type" in input_payload
            or "managed_source" in input_payload
        ):
            raise WebSearchContractViolation(
                "web_search.unsupported_source", "Expected one page preview"
            )
        return (
            "source_extraction_preview",
            input_payload.get("provider", "auto"),
            "deepseek_search",
            "deepseek_fetch",
        )
    return resolve_search_source(input_payload)


def resolve_search_source(payload: dict[str, Any]) -> tuple[str, str, str, str]:
    if (
        "source_url" in payload
        or str(payload.get("intent") or "").strip() == "source_extraction_preview"
    ):
        raise WebSearchContractViolation(
            "web_search.unsupported_source", "Page URLs require an explicit preview"
        )
    query = payload.get("query")
    if not isinstance(query, str) or not query.strip():
        raise WebSearchContractViolation("web_search.query_required", "Search query is required")
    if len(query) > PRODUCT_QUERY_LIMIT:
        raise WebSearchContractViolation(
            "web_search.query_too_long", "Search query exceeds 128 characters"
        )
    if any(name in payload and not isinstance(payload[name], str)
           for name in ("intent", "provider", "source_type", "managed_source")):
        raise WebSearchContractViolation(
            "web_search.unsupported_source", "Search source must be a string"
        )
    intent = str(payload.get("intent") or "general_research").strip()
    requested = str(payload.get("provider") or "auto").strip().lower()
    source = str(payload.get("source_type") or "").strip()
    managed = str(payload.get("managed_source") or "").strip()
    if intent in ZHIHU_SOURCES:
        valid = requested == "zhihu" and source == ZHIHU_SOURCES[intent] and managed in {"", intent}
        provider = "zhihu"
    else:
        valid = (intent in ALLOWED_WEB_SEARCH_INTENTS and requested in {"auto", "deepseek_search"}
                 and source in {"", "web_search"} and managed in {"", "web_search"})
        provider = "deepseek_search"
        source = provider
    if not valid:
        raise WebSearchContractViolation(
            "web_search.unsupported_source", "Unsupported or conflicting search source"
        )
    return intent, requested, provider, source


def validate_public_source_url(value: Any) -> str:
    source_url = value.strip() if isinstance(value, str) else ""
    if any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in source_url):
        raise WebSearchContractViolation("web_search.source_url_invalid", "Invalid public URL")
    if len(source_url) > 2048:
        raise WebSearchContractViolation(
            "web_search.source_url_too_long",
            "source extraction URL exceeds the accepted length",
        )
    try:
        parsed = urlsplit(source_url)
        _ = parsed.port
    except ValueError as error:
        raise WebSearchContractViolation(
            "web_search.source_url_invalid",
            "source extraction requires one valid public HTTP or HTTPS URL",
        ) from error
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise WebSearchContractViolation(
            "web_search.source_url_invalid",
            "source extraction requires one public HTTP or HTTPS URL",
        )
    if parsed.username is not None or parsed.password is not None:
        raise WebSearchContractViolation(
            "web_search.source_url_credentials_forbidden",
            "source extraction URL may not contain credentials",
        )

    host = str(parsed.hostname or "").strip().lower().rstrip(".")
    blocked_suffixes = (".localhost", ".local", ".test")
    if host == "localhost" or host.endswith(blocked_suffixes):
        raise WebSearchContractViolation(
            "web_search.source_url_not_public",
            "source extraction URL must use a public hostname",
        )
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is None and (
        not re.fullmatch(r"[a-z0-9.-]+", host)
        or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host)
    ):
        raise WebSearchContractViolation(
            "web_search.source_url_not_public",
            "source extraction URL may not use an alternate numeric IP address",
        )
    if address is None and "." not in host:
        raise WebSearchContractViolation(
            "web_search.source_url_not_public",
            "source extraction URL must use a public hostname",
        )
    if address is not None and (not address.is_global or address.is_multicast or "%" in host):
        raise WebSearchContractViolation(
            "web_search.source_url_not_public",
            "source extraction URL may not use a private or reserved IP address",
        )
    return source_url


def find_forbidden_web_search_field(value: Any, *, path: str = "") -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key or "").strip().lower()
            current_path = f"{path}.{normalized_key}" if path else normalized_key
            if normalized_key in FORBIDDEN_WEB_SEARCH_KEYS:
                if normalized_key == "direct_wordpress_write" and item is False:
                    continue
                return current_path
            nested = find_forbidden_web_search_field(item, path=current_path)
            if nested:
                return nested
    if isinstance(value, list):
        for index, item in enumerate(value):
            nested = find_forbidden_web_search_field(item, path=f"{path}[{index}]")
            if nested:
                return nested
    return ""


def coerce_positive_int(value: Any, *, default: int, maximum: int) -> int:
    try:
        normalized = int(value)
    except (TypeError, ValueError):
        normalized = default
    return max(1, min(maximum, normalized))
