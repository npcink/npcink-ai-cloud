"""Plan or apply the small, repeatable M4 route configuration.

This is deliberately M4-only. It is not a production migration, does not
create provider connections, and never changes historical vector indexes.
Run it inside the M4 development API container with ``--apply`` to mutate the
M4 database; the default is a read-only dry run.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import CatalogInstance, RoutingBinding, RoutingProfile

REVISION = "m4-route-simplification-20261218"
ALLOWED_ENVIRONMENTS = frozenset({"development", "dev", "test"})
DEEPSEEK_FLASH = "deepseek-global-deepseek-deepseek-flash"
OLLAMA_EMBEDDING = (
    "ollama-m4-embedding-global-ollama-m4-embedding-"
    "npcink-qwen3-vl-embedding-8b-q4-k-m-mmproj-q8"
)
KOLORS = "siliconflow-global-siliconflow-kwai-kolors-kolors"

TEXT_PROFILES = {
    "text.ai", "text.balanced", "text.economy", "text.free-gpt55",
    "text.quality", "wp-ai.classification", "wp-ai.editorial", "wp-ai.short-text",
}
VISION_PROFILES = {"vision.ai", "vision.default"}
EMBEDDING_PROFILES = {"embed.default"}
IMAGE_GENERATION_PROFILES = {"wp-ai.image-generation"}
DISABLED_PROFILES = {
    "audio.narration.default", "audio.narration.quality", "wp-ai.audio-generation",
    "grok-imagine-image-quality", "wp-ai.image-editing",
}
EXPECTED_PROFILES = (
    TEXT_PROFILES | VISION_PROFILES | EMBEDDING_PROFILES |
    IMAGE_GENERATION_PROFILES | DISABLED_PROFILES
)


@dataclass(frozen=True)
class RoutePlan:
    profile_id: str
    execution_kind: str
    candidate_instance_ids: tuple[str, ...]
    allow_fallback: bool
    max_retries: int
    corrected_execution_kind: str | None = None


def plan_for(profile_id: str, execution_kind: str) -> RoutePlan:
    if profile_id in TEXT_PROFILES or profile_id in VISION_PROFILES:
        ids = (DEEPSEEK_FLASH,)
        strict = True
    elif profile_id in EMBEDDING_PROFILES:
        ids = (OLLAMA_EMBEDDING,)
        strict = False
    elif profile_id in IMAGE_GENERATION_PROFILES:
        ids = (KOLORS,)
        strict = False
    elif profile_id in DISABLED_PROFILES:
        ids = ()
        strict = profile_id not in {
            "audio.narration.default",
            "audio.narration.quality",
            "wp-ai.audio-generation",
        }
    else:
        raise ValueError(f"unclassified M4 routing profile: {profile_id}")
    corrected = "image_editing" if profile_id == "wp-ai.image-editing" else None
    return RoutePlan(profile_id, execution_kind, ids, not strict, 0, corrected)


def _validate_environment(settings: Settings) -> None:
    environment = str(settings.environment or "").strip().lower()
    if environment not in ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            "M4 route simplification is development-only; refusing non-development environment"
        )


def _rows(session) -> list[tuple[RoutingProfile, RoutingBinding]]:
    pairs = session.execute(
        select(RoutingProfile, RoutingBinding)
        .join(RoutingBinding, RoutingBinding.profile_id == RoutingProfile.profile_id)
        .order_by(RoutingProfile.profile_id)
    ).all()
    return [(profile, binding) for profile, binding in pairs]


def _instance_ids(session) -> set[str]:
    return set(session.scalars(select(CatalogInstance.instance_id)).all())


def plan_changes(session) -> dict[str, Any]:
    rows = _rows(session)
    profile_ids = {profile.profile_id for profile, _ in rows}
    unknown = sorted(profile_ids - EXPECTED_PROFILES)
    if unknown:
        raise RuntimeError(f"unclassified M4 routing profiles: {unknown}")
    missing = sorted({DEEPSEEK_FLASH, OLLAMA_EMBEDDING, KOLORS} - _instance_ids(session))
    if missing:
        raise RuntimeError(f"required catalog instances missing: {missing}")

    changes: list[dict[str, Any]] = []
    for profile, binding in rows:
        plan = plan_for(profile.profile_id, profile.execution_kind)
        before_ids = list(binding.candidate_instance_ids or [])
        before_policy = dict(profile.default_policy_json or {})
        after_policy = dict(before_policy)
        if profile.profile_id in TEXT_PROFILES or profile.profile_id in VISION_PROFILES:
            after_policy.update(allow_fallback=False, max_retries=0)
        after_kind = plan.corrected_execution_kind or profile.execution_kind
        changed = (
            before_ids != list(plan.candidate_instance_ids)
            or before_policy != after_policy
            or profile.execution_kind != after_kind
            or binding.revision != REVISION
        )
        changes.append({
            "profile_id": profile.profile_id,
            "execution_kind_before": profile.execution_kind,
            "execution_kind_after": after_kind,
            "candidate_instance_ids_before": before_ids,
            "candidate_instance_ids_after": list(plan.candidate_instance_ids),
            "policy_before": before_policy,
            "policy_after": after_policy,
            "revision_before": binding.revision,
            "revision_after": REVISION,
            "changed": changed,
        })
    return {"revision": REVISION, "changes": changes}


def apply(*, settings: Settings, dry_run: bool) -> dict[str, Any]:
    _validate_environment(settings)
    with get_session(settings.database_url) as session:
        result = plan_changes(session)
        if not dry_run:
            repository = CatalogRepository(session)
            for change in result["changes"]:
                profile = session.get(RoutingProfile, change["profile_id"])
                binding = session.get(RoutingBinding, change["profile_id"])
                assert profile is not None and binding is not None
                profile.execution_kind = change["execution_kind_after"]
                profile.default_policy_json = change["policy_after"]
                repository.upsert_routing_binding(
                    profile_id=change["profile_id"],
                    candidate_instance_ids=change["candidate_instance_ids_after"],
                    selection_policy_json=binding.selection_policy_json,
                    revision=REVISION,
                )
            session.commit()
        result["dry_run"] = dry_run
        result["changed_count"] = sum(1 for item in result["changes"] if item["changed"])
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the M4 database")
    args = parser.parse_args()
    result = apply(settings=get_settings(), dry_run=not args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
