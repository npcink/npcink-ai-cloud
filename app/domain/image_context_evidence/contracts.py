from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

IMAGE_CONTEXT_EVIDENCE_ABILITY = "npcink-cloud/image-context-evidence"
IMAGE_CONTEXT_EVIDENCE_ABILITIES = frozenset({IMAGE_CONTEXT_EVIDENCE_ABILITY})
IMAGE_CONTEXT_EVIDENCE_REQUEST_CONTRACT = "image_context_evidence_request.v1"
IMAGE_CONTEXT_EVIDENCE_RESULT_CONTRACT = "image_context_evidence.v1"
IMAGE_CONTEXT_EVIDENCE_EXECUTION_KIND = "image_context_evidence"
IMAGE_CONTEXT_EVIDENCE_PROFILE_ID = "cloud.vision-runtime"
IMAGE_CONTEXT_EVIDENCE_ABILITY_FAMILY = "vision"
IMAGE_CONTEXT_EVIDENCE_DATA_CLASSIFICATION = "public_site_media_metadata"
IMAGE_CONTEXT_EVIDENCE_ARTIFACT_DATA_CLASSIFICATION = "internal"
MAX_IMAGE_CONTEXT_EVIDENCE_ITEMS = 10
MAX_IMAGE_CONTEXT_EVIDENCE_ARTIFACT_BYTES = 24 * 1024 * 1024
IMAGE_CONTEXT_EVIDENCE_ARTIFACT_ID_PATTERN = re.compile(r"^art_[0-9a-f]{32}$")
IMAGE_CONTEXT_EVIDENCE_DISPATCH_INTERACTIVE = "interactive"
IMAGE_CONTEXT_EVIDENCE_DISPATCH_BACKGROUND = "background_completion"
IMAGE_CONTEXT_EVIDENCE_DISPATCH_MODES = frozenset(
    {
        IMAGE_CONTEXT_EVIDENCE_DISPATCH_INTERACTIVE,
        IMAGE_CONTEXT_EVIDENCE_DISPATCH_BACKGROUND,
    }
)

FORBIDDEN_IMAGE_CONTEXT_EVIDENCE_KEYS = frozenset(
    {
        "api_key",
        "apply_decision",
        "apply_policy",
        "approval_decision",
        "callback_secret",
        "cloud_secret",
        "confirm_token",
        "direct_publish",
        "direct_wordpress_write",
        "final_write_policy",
        "final_write_target",
        "headers",
        "metadata_patch",
        "provider_key",
        "provider_secret",
        "publish",
        "secret",
        "set_post_content",
        "update_attachment_metadata",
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


class ImageContextEvidenceContractViolation(ValueError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def validate_image_context_evidence_runtime_contract(
    *,
    ability_name: str,
    contract_version: str,
    input_payload: dict[str, Any],
) -> None:
    if ability_name not in IMAGE_CONTEXT_EVIDENCE_ABILITIES:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.unknown_ability",
            "image context evidence ability_name is not supported",
        )
    if contract_version != IMAGE_CONTEXT_EVIDENCE_REQUEST_CONTRACT:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.contract_mismatch",
            "image context evidence contract_version does not match ability_name",
        )
    if not isinstance(input_payload, dict):
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.invalid_input",
            "image context evidence input must be an object",
        )
    evidence_request = extract_image_context_evidence_request(input_payload)
    if str(evidence_request.get("contract_version") or contract_version) != (
        IMAGE_CONTEXT_EVIDENCE_REQUEST_CONTRACT
    ):
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.input_contract_mismatch",
            "image context evidence input contract_version does not match runtime contract",
        )
    dispatch_mode = image_context_evidence_dispatch_mode(input_payload)
    if dispatch_mode not in IMAGE_CONTEXT_EVIDENCE_DISPATCH_MODES:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.dispatch_mode_invalid",
            "image context evidence dispatch_mode must be interactive or background_completion",
        )
    forbidden_path = find_forbidden_image_context_evidence_field(input_payload)
    if forbidden_path:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.write_or_secret_field_forbidden",
            "image context evidence input may not include provider secret or write/control "
            f"field '{forbidden_path}'",
        )

    items = evidence_request.get("items")
    if not isinstance(items, list) or not items:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.items_required",
            "image context evidence requires at least one item",
        )
    if len(items) > MAX_IMAGE_CONTEXT_EVIDENCE_ITEMS:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.too_many_items",
            f"image context evidence accepts at most {MAX_IMAGE_CONTEXT_EVIDENCE_ITEMS} items",
        )
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ImageContextEvidenceContractViolation(
                "image_context_evidence.invalid_item",
                f"image context evidence item {index} must be an object",
            )
        attachment_id = str(item.get("attachment_id") or "").strip()
        if not attachment_id:
            raise ImageContextEvidenceContractViolation(
                "image_context_evidence.attachment_id_required",
                f"image context evidence item {index} requires attachment_id",
            )
        source_artifact_id = str(item.get("source_artifact_id") or "").strip()
        source_url = str(item.get("source_url") or item.get("url") or "").strip()
        thumbnail_url = str(item.get("thumbnail_url") or "").strip()
        if source_artifact_id and (source_url or thumbnail_url):
            raise ImageContextEvidenceContractViolation(
                "image_context_evidence.image_source_conflict",
                f"image context evidence item {index} must use either source_artifact_id "
                "or public image URLs",
            )
        if not source_artifact_id and not source_url and not thumbnail_url:
            raise ImageContextEvidenceContractViolation(
                "image_context_evidence.image_url_required",
                f"image context evidence item {index} requires source_artifact_id, "
                "source_url, or thumbnail_url",
            )
        if source_artifact_id and (
            IMAGE_CONTEXT_EVIDENCE_ARTIFACT_ID_PATTERN.fullmatch(source_artifact_id) is None
        ):
            raise ImageContextEvidenceContractViolation(
                "image_context_evidence.source_artifact_id_invalid",
                f"image context evidence item {index} source_artifact_id is invalid",
            )
        for field_name, url in (("source_url", source_url), ("thumbnail_url", thumbnail_url)):
            if url:
                _validate_public_image_url(url, field_name=field_name, item_index=index)
        if dispatch_mode == IMAGE_CONTEXT_EVIDENCE_DISPATCH_BACKGROUND:
            attachment_url = str(item.get("attachment_url") or "").strip()
            media_fingerprint = str(item.get("media_fingerprint") or "").strip()
            mime_type = str(item.get("mime_type") or "").strip().lower()
            if not attachment_url:
                raise ImageContextEvidenceContractViolation(
                    "image_context_evidence.background_attachment_url_required",
                    f"background image context evidence item {index} requires attachment_url",
                )
            _validate_public_image_url(
                attachment_url,
                field_name="attachment_url",
                item_index=index,
            )
            if not media_fingerprint or len(media_fingerprint) > 128:
                raise ImageContextEvidenceContractViolation(
                    "image_context_evidence.background_media_fingerprint_required",
                    f"background image context evidence item {index} requires media_fingerprint",
                )
            if not mime_type.startswith("image/"):
                raise ImageContextEvidenceContractViolation(
                    "image_context_evidence.background_mime_type_required",
                    f"background image context evidence item {index} requires image mime_type",
                )


def extract_image_context_evidence_request(input_payload: dict[str, Any]) -> dict[str, Any]:
    nested = input_payload.get("image_context_evidence_request")
    if isinstance(nested, dict):
        return nested
    return input_payload


def image_context_evidence_artifact_ids(input_payload: dict[str, Any]) -> list[str]:
    evidence_request = extract_image_context_evidence_request(input_payload)
    items = evidence_request.get("items")
    if not isinstance(items, list):
        return []
    artifact_ids: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        artifact_id = str(item.get("source_artifact_id") or "").strip()
        if artifact_id:
            artifact_ids.append(artifact_id)
    return artifact_ids


def image_context_evidence_dispatch_mode(input_payload: dict[str, Any]) -> str:
    evidence_request = extract_image_context_evidence_request(input_payload)
    return str(
        evidence_request.get("dispatch_mode") or IMAGE_CONTEXT_EVIDENCE_DISPATCH_INTERACTIVE
    ).strip()


def find_forbidden_image_context_evidence_field(value: Any, *, path: str = "") -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key or "").strip().lower()
            current_path = f"{path}.{normalized_key}" if path else normalized_key
            if normalized_key in FORBIDDEN_IMAGE_CONTEXT_EVIDENCE_KEYS:
                if normalized_key == "direct_wordpress_write" and item is False:
                    continue
                return current_path
            nested = find_forbidden_image_context_evidence_field(item, path=current_path)
            if nested:
                return nested
    if isinstance(value, list):
        for index, item in enumerate(value):
            nested = find_forbidden_image_context_evidence_field(item, path=f"{path}[{index}]")
            if nested:
                return nested
    return ""


def _validate_public_image_url(url: str, *, field_name: str, item_index: int) -> None:
    if len(url) > 2048:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.image_url_too_long",
            f"image context evidence item {item_index} {field_name} is too long",
        )
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ImageContextEvidenceContractViolation(
            "image_context_evidence.image_url_invalid",
            f"image context evidence item {item_index} {field_name} must be an http(s) URL",
        )
