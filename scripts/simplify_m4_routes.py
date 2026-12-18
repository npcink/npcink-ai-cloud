"""Plan or apply the small, repeatable M4 route configuration.

This is deliberately M4-only. It is not a production migration, does not
create provider connections, and never changes historical vector indexes.
Run it inside the M4 development API container with ``--apply`` to mutate the
M4 database; the default is a read-only dry run.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import CatalogInstance, RoutingBinding, RoutingProfile
from app.domain.hosted_model_defaults import RETIRED_TEXT_PROFILES, TEXT_MODEL_CONSUMER_PROFILE_IDS
from app.domain.wordpress_ai_connector.routing_profiles import (
    ADMIN_PROFILE_REVISION_PREFIX,
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
)

REVISION = ADMIN_PROFILE_REVISION_PREFIX + "m4-route-simplification-20261218"
ALLOWED_ENVIRONMENTS = frozenset({"development", "dev", "test"})
DEEPSEEK_FLASH = "deepseek-global-deepseek-deepseek-flash"
OLLAMA_EMBEDDING = (
    "ollama-m4-embedding-global-ollama-m4-embedding-npcink-qwen3-vl-embedding-8b-q4-k-m-mmproj-q8"
)
KOLORS = "siliconflow-global-siliconflow-kwai-kolors-kolors"

TEXT_PROFILES = {
    "text.ai",
    "text.balanced",
    "text.free-gpt55",
    "wp-ai.classification",
    "wp-ai.editorial",
    "wp-ai.short-text",
}
VISION_PROFILES = {"vision.ai", "vision.default"}

EMBEDDING_PROFILES = {"embed.default"}
IMAGE_GENERATION_PROFILES = {"wp-ai.image-generation"}
DISABLED_PROFILES = {
    *RETIRED_TEXT_PROFILES,
    "audio.narration.default",
    "audio.narration.quality",
    "wp-ai.audio-generation",
    "grok-imagine-image-quality",
    "wp-ai.image-editing",
}
TARGETS = {
    **dict.fromkeys(
        (TEXT_PROFILES | VISION_PROFILES) - TEXT_MODEL_CONSUMER_PROFILE_IDS, DEEPSEEK_FLASH
    ),
    **dict.fromkeys(EMBEDDING_PROFILES, OLLAMA_EMBEDDING),
    **dict.fromkeys(IMAGE_GENERATION_PROFILES, KOLORS),
    **dict.fromkeys(DISABLED_PROFILES | TEXT_MODEL_CONSUMER_PROFILE_IDS, None),
}
INSTANCES = {
    DEEPSEEK_FLASH: ("deepseek", "deepseek/deepseek-flash", "responses"),
    OLLAMA_EMBEDDING: (
        "ollama-m4-embedding",
        "ollama-m4-embedding/npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8",
        "embeddings",
    ),
    KOLORS: ("siliconflow", "siliconflow/Kwai-Kolors/Kolors", "image_generations"),
}


def apply(*, settings: Settings, dry_run: bool = True) -> dict[str, Any]:
    if (
        settings.environment not in ALLOWED_ENVIRONMENTS
        or settings.deployment_release != "m4-preview"
    ):
        raise RuntimeError("M4 development-only")
    url = make_url(settings.database_url)
    if url.query or url.port not in (None, 5432):
        raise RuntimeError("Unexpected database options")
    if (url.get_backend_name(), url.host, url.database) != (
        "postgresql",
        "postgres",
        "npcink_ai_cloud",
    ) and not (settings.environment == "test" and url.get_backend_name() == "sqlite"):
        raise RuntimeError("Unexpected M4 database")
    with get_session(settings.database_url) as session:
        profiles = {r.profile_id: r for r in session.scalars(select(RoutingProfile))}
        bindings = {r.profile_id: r for r in session.scalars(select(RoutingBinding))}
        targets = {
            key: value for key, value in TARGETS.items()
            if key not in RETIRED_TEXT_PROFILES or key in profiles
        }
        if profiles.keys() != targets.keys() or bindings.keys() != targets.keys():
            raise RuntimeError("Unexpected M4 profile or binding inventory")
        for key, expected in INSTANCES.items():
            row = session.get(CatalogInstance, key)
            if not row or (row.provider_id, row.model_id, row.endpoint_variant) != expected:
                raise RuntimeError(f"Missing or inconsistent instance: {key}")
        changes = []
        for key, target in sorted(targets.items()):
            profile, binding = profiles[key], bindings[key]
            spec = WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID.get(key)
            kind = spec.execution_kind if spec else profile.execution_kind
            policy = profile.default_policy_json
            if key in TEXT_PROFILES | VISION_PROFILES:
                policy = {**(policy or {}), "allow_fallback": False, "max_retries": 0}
            ids = [target] if target else []
            changed = (
                profile.execution_kind,
                profile.default_policy_json,
                binding.candidate_instance_ids,
                binding.revision,
            ) != (kind, policy, ids, REVISION)
            changes.append(
                dict(profile_id=key, execution_kind=kind, candidates=ids, changed=changed)
            )
            if changed and not dry_run:
                profile.execution_kind, profile.default_policy_json = kind, policy
                binding.candidate_instance_ids, binding.revision = ids, REVISION
        count = sum(item["changed"] for item in changes)
        if count and not dry_run:
            session.commit()
        return dict(revision=REVISION, dry_run=dry_run, changed_count=count, changes=changes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    print(json.dumps(apply(settings=get_settings(), dry_run=not parser.parse_args().apply)))
