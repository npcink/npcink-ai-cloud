from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

RuntimeDataGuardKind = Literal["secret", "pii"]

SECRET_FIELD_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "auth_header",
        "authorization",
        "bearer_token",
        "callback_secret",
        "client_secret",
        "cloud_secret",
        "confirm_token",
        "password",
        "private_key",
        "provider_key",
        "provider_secret",
        "refresh_token",
        "secret",
        "token",
        "webhook_secret",
        "wordpress_password",
        "wordpress_secret",
    }
)
SECRET_FIELD_KEY_COMPACTS = frozenset(key.replace("_", "") for key in SECRET_FIELD_KEYS)

SECRET_VALUE_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bmak1_[A-Za-z0-9_-]{16,}\b"),
)

PII_VALUE_PATTERNS = (
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"),
    re.compile(
        r"\b[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])"
        r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b"
    ),
)
OPAQUE_RUNTIME_VALUE_PATTERNS = (
    re.compile(r"^art_[0-9a-f]{32}$"),
    re.compile(r"^run_[0-9a-f]{32}$"),
    re.compile(r"^mgs_[0-9a-f]{24}$"),
    re.compile(r"^rev_[0-9a-f]{24}$"),
    re.compile(r"^sha256:[0-9a-f]{64}$"),
)


@dataclass(frozen=True, slots=True)
class RuntimeDataGuardFinding:
    kind: RuntimeDataGuardKind
    path: str
    code: str


def find_runtime_data_guard_finding(
    value: Any,
    *,
    path: str = "input",
    ability_name: str = "",
    contract_version: str = "",
    public_projection: bool = False,
) -> RuntimeDataGuardFinding | None:
    # Use the existing opaque SHA-256 form only in the scan copy. The signed
    # payload and the media contract still require the original, exact digest.
    if (
        ability_name == "npcink-cloud/site-knowledge-sync"
        and contract_version == "site_knowledge_sync.v1"
        and isinstance(value, dict)
        and value.get("media_surface") == "wordpress_native_media_v1"
    ):

        def digest(item: Any) -> Any:
            if isinstance(item, str) and re.fullmatch(r"[0-9a-f]{64}", item):
                return "sha256:" + item
            return item

        if value.get("action") == "index" and "sha256" in value:
            value = {**value, "sha256": digest(value["sha256"])}
        elif value.get("action") == "withdraw" and isinstance(value.get("items"), dict):
            value = {
                **value,
                "items": {
                    k: digest(v)
                    if isinstance(k, str) and re.fullmatch(r"[1-9][0-9]{0,9}", k)
                    else v
                    for k, v in value["items"].items()
                },
            }
    sync = (
        ability_name == "npcink-cloud/site-knowledge-sync"
        and contract_version == "site_knowledge_sync.v1"
        and isinstance(value, dict)
    )
    site_knowledge_sync = sync and value.get("contract_version") == "site_knowledge_sync.v1"
    public_fields: set[tuple[str | int, ...]] = set()
    if sync and public_projection and "media_surface" not in value:
        from app.domain.site_knowledge.contracts import valid_article_change

        if "index_surface" in value:
            if valid_article_change(value):
                public_fields.update(("documents", 0, k) for k in ("title", "content_excerpt"))
        elif site_knowledge_sync and value.get("sync_mode") in ("refresh", "rebuild"):
            docs = value.get("documents")
            if isinstance(docs, list):
                for i, doc in enumerate(docs):
                    if _public_projection(doc):
                        public_fields.update(
                            ("documents", i, k) for k in ("title", "content_excerpt")
                        )
                        excerpt = doc.get("excerpt")
                        if isinstance(excerpt, str) and doc["content_excerpt"].startswith(excerpt):
                            public_fields.add(("documents", i, "excerpt"))
    return _find_runtime_data_guard_finding(
        value,
        path=path,
        location=(),
        site_knowledge_sync=site_knowledge_sync,
        public_fields=public_fields,
    )


def _public_projection(doc: Any) -> bool:
    from app.domain.site_knowledge.contracts import (
        SiteKnowledgeContractViolation,
        looks_like_comment_document,
        looks_like_media_document,
        valid_projected_text,
    )
    from app.domain.site_knowledge.delivery_evidence import (
        PUBLIC_TEXT_V3,
        normalize_delivery_evidence,
    )

    if not (
        isinstance(doc, dict)
        and doc.get("post_type") in ("post", "page")
        and doc.get("post_status") == "publish"
        and type(doc.get("post_id")) is int
        and doc["post_id"] > 0
        and doc.get("source_type", doc["post_type"]) == doc["post_type"]
        and not looks_like_comment_document(doc)
        and not looks_like_media_document(doc)
    ):
        return False
    try:
        if not valid_projected_text(doc, native=False):
            return False
        evidence = normalize_delivery_evidence(doc.get("delivery_evidence"), doc["content_excerpt"])
    except (SiteKnowledgeContractViolation, UnicodeError):
        return False
    return bool(evidence and evidence["projection_version"] == PUBLIC_TEXT_V3)


def _find_runtime_data_guard_finding(
    value: Any,
    *,
    path: str,
    location: tuple[str | int, ...],
    site_knowledge_sync: bool,
    public_fields: set[tuple[str | int, ...]],
) -> RuntimeDataGuardFinding | None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key or "").strip()
            current_path = f"{path}.{key_text}" if key_text else path
            if _is_secret_field_key(key_text):
                return RuntimeDataGuardFinding(
                    kind="secret",
                    path=current_path,
                    code="secret_field",
                )
            nested = _find_runtime_data_guard_finding(
                item,
                path=current_path,
                location=(*location, str(key)),
                site_knowledge_sync=site_knowledge_sync,
                public_fields=public_fields,
            )
            if nested is not None:
                return nested
        return None

    if isinstance(value, list):
        for index, item in enumerate(value):
            nested = _find_runtime_data_guard_finding(
                item,
                path=f"{path}[{index}]",
                location=(*location, index),
                site_knowledge_sync=site_knowledge_sync,
                public_fields=public_fields,
            )
            if nested is not None:
                return nested
        return None

    if isinstance(value, str):
        if _contains_secret_value(value):
            return RuntimeDataGuardFinding(kind="secret", path=path, code="secret_value")
        # This exact contract field is a revision digest, not media text or a phone number.
        if (
            site_knowledge_sync
            and len(location) == 3
            and location[0] == "media_items"
            and isinstance(location[1], int)
            and location[2] == "media_fingerprint"
            and re.fullmatch(r"[0-9a-f]{64}", value)
        ):
            return None
        if location not in public_fields and _contains_pii_value(value):
            return RuntimeDataGuardFinding(kind="pii", path=path, code="pii_value")

    return None


def _is_secret_field_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")
    compact = normalized.replace("_", "")
    return normalized in SECRET_FIELD_KEYS or compact in SECRET_FIELD_KEY_COMPACTS


def _contains_secret_value(value: str) -> bool:
    if not value:
        return False
    return any(pattern.search(value) for pattern in SECRET_VALUE_PATTERNS)


def _contains_pii_value(value: str) -> bool:
    if not value:
        return False
    if any(pattern.fullmatch(value) for pattern in OPAQUE_RUNTIME_VALUE_PATTERNS):
        return False
    return any(pattern.search(value) for pattern in PII_VALUE_PATTERNS)
