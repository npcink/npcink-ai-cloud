from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

SITE_KNOWLEDGE_SEARCH_ABILITY = "npcink-cloud/site-knowledge-search"
SITE_KNOWLEDGE_STATUS_ABILITY = "npcink-cloud/site-knowledge-status"
SITE_KNOWLEDGE_SYNC_ABILITY = "npcink-cloud/site-knowledge-sync"

SITE_KNOWLEDGE_ABILITIES = frozenset(
    {
        SITE_KNOWLEDGE_SEARCH_ABILITY,
        SITE_KNOWLEDGE_STATUS_ABILITY,
        SITE_KNOWLEDGE_SYNC_ABILITY,
    }
)

SITE_KNOWLEDGE_CONTRACTS = {
    SITE_KNOWLEDGE_SEARCH_ABILITY: "site_knowledge_search.v1",
    SITE_KNOWLEDGE_STATUS_ABILITY: "site_knowledge_status.v1",
    SITE_KNOWLEDGE_SYNC_ABILITY: "site_knowledge_sync.v1",
}

SITE_KNOWLEDGE_PROFILE_ID = "site-knowledge.managed"
SITE_KNOWLEDGE_EXECUTION_KIND = "knowledge"
SITE_KNOWLEDGE_ABILITY_FAMILY = "knowledge"
SITE_KNOWLEDGE_DATA_CLASSIFICATION = "public_site_content"
NATIVE_ARTICLES_SURFACE = "wordpress_native_articles_v1"
MAX_SITE_KNOWLEDGE_STATUS_POST_IDS = 1000
MAX_SOURCE_ITEMS = 100
MAX_SOURCE_PASSAGES = 24
MAX_SOURCE_PASSAGE_CHARS = 1200
MAX_SOURCE_PASSAGES_TOTAL_CHARS = 12000

ALLOWED_SEARCH_INTENTS = frozenset(
    {
        "site_search",
        "related_content",
        "writing_context",
        "internal_links",
        "refresh_suggestions",
        "image_context",
        "media_library_search",
        "faq_candidates",
        "content_gap_analysis",
        "duplicate_check",
        "writing_support_plan",
    }
)
ALLOWED_RESULT_GRANULARITIES = frozenset({"chunk", "document"})
PUBLIC_POST_STATUSES = frozenset({"publish"})
# Cloud-side marker for indexed sources that a completed full-manifest sync no
# longer lists. It is not a WordPress status: retrieval only serves public
# statuses, so stale-marked rows stay auditable while staying unreachable.
SITE_KNOWLEDGE_STALE_POST_STATUS = "stale"
PUBLIC_POST_TYPES = frozenset({"post", "page", "attachment"})
PUBLIC_SOURCE_TYPES = frozenset({"post", "page", "comment", "media"})

FORBIDDEN_WRITE_KEYS = frozenset(
    {
        "apply_policy",
        "callback_secret",
        "cloud_secret",
        "confirm_token",
        "direct_publish",
        "direct_wordpress_write",
        "final_write_policy",
        "final_write_target",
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


class SiteKnowledgeContractViolation(ValueError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def validate_delivery_sources(payload: dict[str, Any]) -> None:
    if payload.get("comments"):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.scope_invalid", "Comment delivery is retired"
        )
    for field in ("documents", "media_items"):
        items = payload.get(field, [])
        if not isinstance(items, list):
            raise SiteKnowledgeContractViolation("site_knowledge.scope_invalid", "Expected list")
        for doc in items:
            if not isinstance(doc, dict):
                raise SiteKnowledgeContractViolation(
                    "site_knowledge.scope_invalid", "Expected source object"
                )
            if (looks_like_comment_document(doc) or doc.get("source_type") == "comment"
                    or doc.get("post_type") == "comment"):
                raise SiteKnowledgeContractViolation(
                    "site_knowledge.scope_invalid", "Comment delivery is retired"
                )
            if field == "media_items" and (
                type(doc.get("attachment_id")) is not int or not 0 < doc["attachment_id"] < 2**63
                or doc.get("source_type", "media") != "media"
                or doc.get("post_type", "attachment") != "attachment"
                or {"post_id", "content_excerpt", "delivery_evidence"}.intersection(doc)
            ):
                raise SiteKnowledgeContractViolation(
                    "site_knowledge.scope_invalid", "Expected attachment identity"
                )


def reject_comment_search(filters: Any) -> None:
    if not isinstance(filters, dict):
        return
    for field in ("post_types", "source_types"):
        values = filters.get(field, [])
        if any(str(item).strip().lower() == "comment" for item in (
            values if isinstance(values, list) else [values]
        )):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.scope_invalid", "Comment retrieval is retired"
            )


def validate_site_knowledge_runtime_contract(
    *,
    ability_name: str,
    contract_version: str,
    input_payload: dict[str, Any],
) -> None:
    expected_contract = SITE_KNOWLEDGE_CONTRACTS.get(ability_name)
    if expected_contract is None:
        raise SiteKnowledgeContractViolation(
            "site_knowledge.unknown_ability",
            "site knowledge ability_name is not supported",
        )
    if contract_version != expected_contract:
        raise SiteKnowledgeContractViolation(
            "site_knowledge.contract_mismatch",
            "site knowledge contract_version does not match ability_name",
        )
    if not isinstance(input_payload, dict):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.invalid_input",
            "site knowledge input must be an object",
        )
    if "index_surface" in input_payload:
        if ability_name != SITE_KNOWLEDGE_SYNC_ABILITY or not valid_article_change(input_payload):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.scope_invalid", "Invalid native article change"
            )
    elif str(input_payload.get("contract_version") or contract_version) != expected_contract:
        raise SiteKnowledgeContractViolation(
            "site_knowledge.input_contract_mismatch",
            "site knowledge input contract_version does not match runtime contract",
        )
    if ability_name == SITE_KNOWLEDGE_SYNC_ABILITY and "index_surface" not in input_payload:
        from app.domain.site_knowledge.delivery_evidence import PUBLIC_TEXT_V3

        validate_delivery_sources(input_payload)
        documents = input_payload.get("documents")
        for doc in documents if isinstance(documents, list) else ():
            evidence = doc.get("delivery_evidence") if isinstance(doc, dict) else None
            if (
                isinstance(evidence, dict) and evidence.get("projection_version") == PUBLIC_TEXT_V3
                and not looks_like_media_document(doc) and not looks_like_comment_document(doc)
                and not valid_projected_text(doc)
            ):
                raise SiteKnowledgeContractViolation(
                    "site_knowledge.invalid_projection", "Expected public projected text"
                )
    if str(input_payload.get("write_posture") or "") != "suggestion_only":
        raise SiteKnowledgeContractViolation(
            "site_knowledge.write_posture_required",
            "site knowledge input must use suggestion_only write_posture",
        )
    if ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY:
        reject_comment_search(input_payload.get("filters"))
    if "search_surface" in input_payload:
        limit = input_payload.get("max_results", 5)
        if (
            ability_name != SITE_KNOWLEDGE_SEARCH_ABILITY
            or input_payload["search_surface"] != NATIVE_ARTICLES_SURFACE
            or input_payload.get("intent") != "site_search"
            or input_payload.get("result_granularity") != "document"
            or not isinstance(input_payload.get("query"), str)
            or type(limit) is not int or not 1 <= limit <= 50
            or input_payload.get("filters") != {
                "post_types": ["post"], "source_types": ["post"], "status": ["publish"],
            }
        ):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.search_surface_invalid",
                "native article search requires published post documents only",
            )
    result_granularity = input_payload.get("result_granularity")
    if result_granularity is not None and str(result_granularity).strip() not in (
        ALLOWED_RESULT_GRANULARITIES
    ):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.result_granularity_unsupported",
            "site knowledge result_granularity must be chunk or document",
        )
    source_passages = normalize_source_passages(input_payload.get("source_passages"))
    if source_passages and str(input_payload.get("intent") or "site_search") != "internal_links":
        raise SiteKnowledgeContractViolation(
            "site_knowledge.source_passages_intent_not_allowed",
            "site knowledge source_passages are allowed only for internal_links",
        )
    forbidden_path = find_forbidden_write_field(input_payload)
    if forbidden_path:
        raise SiteKnowledgeContractViolation(
            "site_knowledge.write_field_forbidden",
            f"site knowledge input may not include write/control field '{forbidden_path}'",
        )
    normalize_source_items(input_payload, ability_name=ability_name)
    normalize_media_source_page(input_payload, ability_name=ability_name)


def normalize_media_source_page(
    input_payload: dict[str, Any], *, ability_name: str
) -> tuple[int, int] | None:
    """A bounded read of derived identities; never a WordPress deletion signal."""
    if "media_source_page" not in input_payload:
        return None
    page = input_payload["media_source_page"]
    if (
        ability_name != SITE_KNOWLEDGE_STATUS_ABILITY
        or {"site_id", "customer_id", "account_id", "source_items", "post_ids",
            "media_attachment_ids"}.intersection(input_payload)
        or not isinstance(page, dict)
        or set(page) != {"after_source_id", "limit"}
        or type(page["after_source_id"]) is not int
        or not 0 <= page["after_source_id"] < 2**63
        or type(page["limit"]) is not int
        or not 1 <= page["limit"] <= 100
    ):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.media_source_page_invalid",
            "media_source_page requires status-only integer cursor and limit 1 to 100",
        )
    return page["after_source_id"], page["limit"]


def normalize_source_items(
    input_payload: dict[str, Any], *, ability_name: str
) -> list[tuple[str, int]] | None:
    """No selector is valid for refresh/status, never for deletion."""
    if ability_name == SITE_KNOWLEDGE_SYNC_ABILITY:
        mode = str(input_payload.get("sync_mode", "refresh")).strip().lower()
        if mode not in ("refresh", "delete") or (
            mode == "delete" and "source_items" not in input_payload
        ):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.invalid_sync_mode", "Expected refresh or a typed deletion"
            )
    if "source_items" not in input_payload:
        return None
    is_delete = ability_name == SITE_KNOWLEDGE_SYNC_ABILITY
    if ability_name not in (SITE_KNOWLEDGE_SYNC_ABILITY, SITE_KNOWLEDGE_STATUS_ABILITY) or (
        is_delete and str(input_payload.get("sync_mode") or "").strip().lower() != "delete"
    ):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.source_selector_conflict",
            "source_items is available only for typed delete or status",
        )
    conflicts = {"site_id", "customer_id", "account_id"}
    if is_delete:
        conflicts.update({"post_ids", "documents", "comments", "media_items", "maintenance"})
    if conflicts.intersection(input_payload):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.source_selector_conflict",
            "source_items may not override authenticated scope or mix delete selectors",
        )
    value = input_payload["source_items"]
    allowed_types = {"post", "page", "media"} if is_delete else PUBLIC_SOURCE_TYPES
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SOURCE_ITEMS:
        raise SiteKnowledgeContractViolation(
            "site_knowledge.source_items_invalid", "source_items must contain 1 to 100 identities"
        )
    identities: list[tuple[str, int]] = []
    for item in value:
        if (
            not isinstance(item, dict)
            or set(item) != {"source_type", "source_id"}
            or not isinstance(item["source_type"], str)
            or item["source_type"] not in allowed_types
            or type(item["source_id"]) is not int
            or item["source_id"] <= 0
        ):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.source_items_invalid",
                "source_items requires exact source_type and positive integer source_id",
            )
        identity = (item["source_type"], item["source_id"])
        if identity not in identities:
            identities.append(identity)
    return identities


def find_forbidden_write_field(value: Any, *, path: str = "") -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key or "").strip().lower()
            current_path = f"{path}.{normalized_key}" if path else normalized_key
            if normalized_key in FORBIDDEN_WRITE_KEYS:
                if normalized_key == "direct_wordpress_write" and item is False:
                    continue
                return current_path
            nested = find_forbidden_write_field(item, path=current_path)
            if nested:
                return nested
    if isinstance(value, list):
        for index, item in enumerate(value):
            nested = find_forbidden_write_field(item, path=f"{path}[{index}]")
            if nested:
                return nested
    return ""


def normalize_source_passages(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.source_passages_invalid",
            "site knowledge source_passages must be a list of strings",
        )
    if len(value) > MAX_SOURCE_PASSAGES:
        raise SiteKnowledgeContractViolation(
            "site_knowledge.source_passages_too_many",
            f"site knowledge source_passages accepts at most {MAX_SOURCE_PASSAGES} items",
        )

    passages: list[str] = []
    total_chars = 0
    for passage in value:
        if not isinstance(passage, str):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.source_passages_invalid",
                "site knowledge source_passages must contain only strings",
            )
        normalized = " ".join(passage.split())
        if not normalized:
            continue
        if len(normalized) > MAX_SOURCE_PASSAGE_CHARS:
            raise SiteKnowledgeContractViolation(
                "site_knowledge.source_passage_too_long",
                (
                    "each site knowledge source passage accepts at most "
                    f"{MAX_SOURCE_PASSAGE_CHARS} characters"
                ),
            )
        total_chars += len(normalized)
        if total_chars > MAX_SOURCE_PASSAGES_TOTAL_CHARS:
            raise SiteKnowledgeContractViolation(
                "site_knowledge.source_passages_too_large",
                (
                    "site knowledge source_passages accepts at most "
                    f"{MAX_SOURCE_PASSAGES_TOTAL_CHARS} total characters"
                ),
            )
        passages.append(normalized)
    return passages


def coerce_positive_int(value: Any, *, default: int, maximum: int) -> int:
    try:
        normalized = int(value)
    except (TypeError, ValueError):
        normalized = default
    return max(1, min(maximum, normalized))


ARTICLE_CHANGE_VERSION = "native_article_change.v1"


def is_reference_query(payload: dict[str, Any]) -> bool:
    """An ordinary standalone query limited to published WordPress text."""
    filters = payload.get("filters", {})
    if filters == []:  # WordPress serializes an empty PHP array as [].
        filters = {}
    return (
        "search_surface" not in payload and "media_surface" not in payload
        and payload.get("intent") in ("site_search", "internal_links", "related_content",
                                      "writing_context")
        and isinstance(filters, dict)
        and filters.get("status", ["publish"]) == ["publish"]
        and all(isinstance(filters.get(k, []), list)
                and all(t in ("post", "page") for t in filters.get(k, []))
                for k in ("source_types", "post_types"))
    )


def valid_article_change(payload: dict) -> bool:
    if "operation_source" in payload and (
        payload["operation_source"] not in ("admin_start", "admin_continue")
        or not payload.get("documents")
    ):
        return False
    if (
        set(payload) - {"operation_source"}
        != {
            "contract_version",
            "index_surface",
            "source_revision",
            "sync_mode",
            "post_ids",
            "documents",
            "withdrawn_post_ids",
            "write_posture",
            "direct_wordpress_write",
        }
        or type(payload["source_revision"]) is not int
        or not 0 < payload["source_revision"] < 2**63
        or payload["index_surface"] != NATIVE_ARTICLES_SURFACE
        or payload["sync_mode"] != "refresh"
        or payload["contract_version"] != ARTICLE_CHANGE_VERSION
        or payload["write_posture"] != "suggestion_only"
        or payload["direct_wordpress_write"] is not False
    ):
        return False
    ids, docs, gone = payload["post_ids"], payload["documents"], payload["withdrawn_post_ids"]
    if not (isinstance(ids, list) and len(ids) == 1 and type(ids[0]) is int and 0 < ids[0] < 2**63):
        return False
    if docs == []:
        return gone == ids and type(gone[0]) is int
    if not (isinstance(docs, list) and len(docs) == 1 and isinstance(docs[0], dict) and gone == []):
        return False
    doc = docs[0]
    from app.domain.site_knowledge.delivery_evidence import (
        PUBLIC_TEXT_V3,
        normalize_delivery_evidence,
    )

    if not (
        set(doc) == {
            "post_id", "post_type", "post_status", "title", "content_excerpt",
            "url", "modified_gmt", "delivery_evidence", "taxonomies",
        }
        and type(doc["post_id"]) is int and doc["post_id"] == ids[0]
        and doc["post_type"] in ("post", "page") and doc["post_status"] == "publish"
        and isinstance(doc["url"], str) and len(doc["url"]) <= 2000
        and doc["url"].startswith(("https://", "http://"))
        and isinstance(doc["modified_gmt"], str)
        and re.fullmatch(r"[0-9]{4}(-[0-9]{2}){2} [0-9]{2}(:[0-9]{2}){2}", doc["modified_gmt"])
        and isinstance(doc["taxonomies"], dict)
        and set(doc["taxonomies"]) == {"category", "post_tag"}
        and all(
            isinstance(terms, list) and len(terms) <= 10
            and all(isinstance(term, str) and len(term) <= 50 for term in terms)
            for terms in doc["taxonomies"].values()
        )
    ):
        return False
    try:
        link = urlsplit(doc["url"])
        if (not link.hostname or link.username is not None or link.port == 0
                or re.search(r"[\s\x00-\x1f\x7f\\]", doc["url"]) or not valid_projected_text(doc)):
            return False
        datetime.strptime(doc["modified_gmt"], "%Y-%m-%d %H:%M:%S")
        evidence = normalize_delivery_evidence(doc["delivery_evidence"], doc["content_excerpt"])
        return bool(
            evidence and evidence == doc["delivery_evidence"]
            and evidence["projection_version"] == PUBLIC_TEXT_V3
        )
    except (SiteKnowledgeContractViolation, ValueError):
        return False


def looks_like_comment_document(document: dict[str, Any]) -> bool:
    return "comment_id" in document or "comment_status" in document


def looks_like_media_document(document: dict[str, Any]) -> bool:
    return (
        "attachment_id" in document
        or str(document.get("source_type") or "").strip().lower() == "media"
        or str(document.get("post_type") or "").strip().lower() == "attachment"
    )


def valid_projected_text(doc: dict[str, Any]) -> bool:
    return (
        isinstance(doc.get("title"), str)
        and len(doc["title"].encode()) <= 200
        and isinstance(doc.get("content_excerpt"), str)
        and len(doc["content_excerpt"].encode()) <= 48000
        and not any(
            re.search(r"(?i)\[/?(?:content_hide|hide|vip|zrz_file|b2_file)\b|</?[a-z][^>]*>", field)
            for field in (doc["title"], doc["content_excerpt"])
        )
        and bool((doc["title"] + doc["content_excerpt"]).strip())
    )
