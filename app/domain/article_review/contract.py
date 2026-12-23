from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from app.domain.article_review.identity import ABILITY, PROFILE, REQUEST_CONTRACT, RESULT_CONTRACT
from app.domain.runtime.errors import RuntimeExecutionContractError
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.provider_execution import ProviderOutputFinalizationError

MAX_FINDINGS = 12
TRANSIENT_SNAPSHOT_ATTR = "_article_review_snapshot"
CHECKS = ("language", "logic", "content_risk")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def utf16_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


class ReviewBlock(_StrictModel):
    block_ref: str = Field(pattern=r"^b[1-9][0-9]{0,3}$")
    kind: Literal["title", "excerpt", "body"]
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def bounded_text(cls, value: str) -> str:
        if not value.strip() or utf16_length(value) > 1600:
            raise ValueError("block exceeds UTF-16 limit")
        return value


class ReviewSnapshot(_StrictModel):
    instruction: str = Field(min_length=1, max_length=4096)
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    language: Literal["zh-CN"]
    checks: list[Literal["language", "logic", "content_risk"]] = Field(min_length=1, max_length=3)
    offset_unit: Literal["utf16_code_units"]
    blocks: list[ReviewBlock] = Field(min_length=1, max_length=80)

    def canonical_hash(self) -> str:
        canonical = [
            REQUEST_CONTRACT,
            self.language,
            self.checks,
            self.instruction,
            [[b.block_ref, b.kind, b.text] for b in self.blocks],
        ]
        return hashlib.sha256(
            json.dumps(canonical, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()


def validate_snapshot(payload: dict[str, Any]) -> ReviewSnapshot:
    try:
        snapshot = ReviewSnapshot.model_validate(payload)
        if not snapshot.instruction.strip() or len(snapshot.instruction.encode()) > 4096:
            raise ValueError("invalid instruction")
        if snapshot.checks != [c for c in CHECKS if c in snapshot.checks]:
            raise ValueError("checks must be unique and canonical")
        if len({b.block_ref for b in snapshot.blocks}) != len(snapshot.blocks):
            raise ValueError("duplicate block")
        if sum(utf16_length(b.text) for b in snapshot.blocks) > 30000:
            raise ValueError("text exceeds UTF-16 limit")
        if sum(len(b.text.encode("utf-8")) for b in snapshot.blocks) > 100000:
            raise ValueError("text exceeds byte limit")
        if snapshot.canonical_hash() != snapshot.snapshot_sha256:
            raise ValueError("snapshot mismatch")
        return snapshot
    except (ValidationError, ValueError, UnicodeError):
        # Never expose Pydantic errors: they include the original input text.
        raise RuntimeExecutionContractError(
            "article_review.invalid_snapshot", "article review snapshot is invalid"
        ) from None


def validate_request(request: RuntimeRequest) -> ReviewSnapshot:
    if (
        request.ability_name != ABILITY
        or request.contract_version != REQUEST_CONTRACT
        or request.profile_id != PROFILE
        or request.execution_kind != "text"
        or request.ability_family != "text"
        or request.execution_pattern != "inline"
        or request.data_classification != "pii"
        or request.storage_mode != "no_store"
        or request.retention_ttl != 0
        or request.retry_max != 0
        or not 1 <= request.timeout_seconds <= 30
        or request.callback_url
        or request.task_backend
        or request.policy != {"allow_fallback": False}
    ):
        raise RuntimeExecutionContractError(
            "article_review.invalid_contract",
            "article review requires its inline pii/no_store contract without retries or fallback",
        )
    return validate_snapshot(request.input_payload)


def validate_policy(policy: dict[str, object]) -> None:
    """Fail before execution if service defaults/overrides widen this read-only lane."""
    backend = policy.get("task_backend")
    if (
        policy.get("allow_fallback") is not False
        or policy.get("max_retries", 0) != 0
        or policy.get("retention_ttl", 0) != 0
        or policy.get("storage_mode") != "no_store"
        or policy.get("runtime_callback")
        or policy.get("callback_url")
        or (isinstance(backend, dict) and backend.get("enabled"))
    ):
        raise RuntimeExecutionContractError(
            "article_review.policy_not_allowed", "article review execution policy is not allowed"
        )


def build_provider_input(payload: dict[str, Any]) -> dict[str, Any]:
    snapshot = validate_snapshot(payload)
    return {
        "messages": [
            {
                "role": "system",
                "content": snapshot.instruction,
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "checks": snapshot.checks,
                        "blocks": [b.model_dump() for b in snapshot.blocks],
                    },
                    ensure_ascii=False,
                ),
            },
        ],
        "params": {"temperature": 0, "max_tokens": 2400, "thinking": {"budget": "low"}},
    }


class _Evidence(_StrictModel):
    block_ref: str
    quote: str = Field(min_length=1)
    occurrence: StrictInt = Field(ge=0, le=30000)


class _Finding(_StrictModel):
    check: str | None = None
    kind: str = Field(pattern=r"^[a-z][a-z_]{0,47}$")
    evidence: list[_Evidence] = Field(min_length=1, max_length=3)
    reason: str = Field(min_length=1)
    review_direction: str = Field(min_length=1)
    scope: str | None = Field(default=None, pattern=r"^[a-z][a-z_]{0,47}$")
    context: str | None = Field(default=None, pattern=r"^[a-z][a-z_]{0,47}$")


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("invalid JSON constant")


def _aligned_evidence(snapshot: ReviewSnapshot, item: _Evidence) -> dict[str, Any] | None:
    block = next((b for b in snapshot.blocks if b.block_ref == item.block_ref), None)
    if block is None or utf16_length(item.quote) > 240:
        return None
    start = 0
    for _ in range(item.occurrence + 1):
        index = block.text.find(item.quote, start)
        if index < 0:
            return None
        start = index + len(item.quote)
    return {
        "block_ref": item.block_ref,
        "start": utf16_length(block.text[:index]),
        "end": utf16_length(block.text[:start]),
        "quote": item.quote,
    }


def build_result(provider_output: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Return only independently aligned hints; raw output never leaves this boundary."""
    try:
        snapshot = validate_snapshot(payload)
        raw = provider_output.get("output_text")
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > 24000:
            raise ValueError("missing or oversized model output")
        decoded = json.loads(raw, object_pairs_hook=_strict_object, parse_constant=_reject_constant)
        extended = snapshot.checks != ["language"]
        if not isinstance(decoded, dict) or set(decoded) != (
            {"checks", "findings"} if extended else {"findings"}
        ):
            raise ValueError("invalid top-level shape")
        checks = {c: {"status": "not_checked", "reason_code": "not_supported"} for c in CHECKS}
        if extended:
            declared = decoded["checks"]
            if not isinstance(declared, dict) or set(declared) != set(snapshot.checks):
                raise ValueError("missing check coverage")
            for category, state in declared.items():
                if (
                    not isinstance(state, dict)
                    or set(state) != {"status", "reason_code"}
                    or (state["status"], state["reason_code"])
                    not in (
                        ("completed", "none"),
                        ("partial", "analysis_incomplete"),
                        ("refused", "provider_refused"),
                    )
                ):
                    raise ValueError("invalid check status")
                checks[category] = dict(state)
        else:
            checks["language"] = {"status": "completed", "reason_code": "none"}
        findings = decoded["findings"]
        if not isinstance(findings, list) or len(findings) > MAX_FINDINGS:
            raise ValueError("invalid findings")
        valid: list[dict[str, Any]] = []
        invalid = 0
        for finding in findings:
            # Unknown fields (including corrections/HTML/actions) reject the entire result.
            checked = _Finding.model_validate(finding)
            category = checked.check if extended else "language"
            if (
                (not extended and "check" in finding)
                or category is None
                or category not in snapshot.checks
                or checks[category]["status"] not in ("completed", "partial")
                or any(finding[key] is None for key in finding)
            ):
                raise ValueError("unrequested or malformed finding")
            evidence = [_aligned_evidence(snapshot, e) for e in checked.evidence]
            if (
                any(e is None for e in evidence)
                or utf16_length(checked.reason) > 600
                or utf16_length(checked.review_direction) > 400
            ):
                invalid += 1
                checks[category] = {"status": "partial", "reason_code": "invalid_output"}
                continue
            valid.append(
                {
                    **checked.model_dump(exclude_none=True, exclude={"evidence"}),
                    "check": category,
                    "evidence": evidence,
                }
            )
        return {
            "contract_version": RESULT_CONTRACT,
            "snapshot_sha256": snapshot.snapshot_sha256,
            "checks": checks,
            "findings": valid,
            "invalid_finding_count": invalid,
            "result_limit_reached": len(findings) == MAX_FINDINGS,
        }
    except (
        ValidationError,
        ValueError,
        UnicodeError,
        KeyError,
        RecursionError,
        RuntimeExecutionContractError,
    ):
        raise ProviderOutputFinalizationError(
            "article_review.invalid_output", "article review output could not be verified"
        ) from None
