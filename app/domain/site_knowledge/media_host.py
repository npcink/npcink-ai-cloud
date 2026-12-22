"""Trusted development host reconciliation. No HTTP entry, scheduler or provider calls."""

import json
import re
import sys
from hashlib import sha256
from typing import Any

from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import RunRecord, ServiceSetting, SiteKnowledgeChunk
from app.domain.site_knowledge import media_projection
from app.domain.site_knowledge.native_media import (
    VL_SPACE_ID,
    _index,
    _manifest,
    _require,
    _withdrawal_valid,
    host_revision,
)
from app.domain.site_knowledge.repository import SiteKnowledgeRepository


def prior_digest(items: dict[str, str]) -> str:
    return sha256(json.dumps(items, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _decode(raw: bytes) -> dict[str, Any]:
    _require(len(raw) <= 16384)
    value = json.loads(raw)
    _require(isinstance(value, dict))
    return value


def reconcile(settings: Settings, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Issue exact pins from the authorized host, never from a runtime request."""
    _require(
        settings.environment in {"development", "test"}
        and settings.site_knowledge_vector_backend == "postgres_json"
    )
    site, scope, expected, items = (snapshot[k] for k in ("site", "scope", "generation", "items"))
    _require(
        set(snapshot) == {"site", "scope", "generation", "items", "prior_digest"}
        and isinstance(snapshot["prior_digest"], str)
        and re.fullmatch("[a-f0-9]{64}", snapshot["prior_digest"])
        and isinstance(site, str)
        and isinstance(scope, str)
        and re.fullmatch("[a-f0-9]{64}", scope)
        and _withdrawal_valid(items, expected, allow_empty=True)
    )
    with get_session(settings.database_url) as s:
        index = _index(s, site)
        cfg = _manifest(s, index)
        _require(cfg.get("host_sync_v1") == scope)
        generation = cfg["generation"]
        # The same locked grant supplies both the proof and the deletion loop.
        proof = prior_digest(cfg["items"])
        if expected != generation:
            # Recover a lost response without allowing an old request to mutate a newer grant.
            _require(expected == cfg.get("previous_generation"))
            return {
                "refresh": generation,
                "prior_digest": proof,
                "prior_ids": sorted(cfg["items"]),
            }
        _require(snapshot["prior_digest"] == proof)
        repo = SiteKnowledgeRepository(s)
        previous = cfg["items"]
        epochs = cfg.get("host_epochs", {})
        changed: set[int] = set()
        if items != previous:
            for key, old in previous.items():
                if items.get(key) != old:
                    changed.add(int(key))
                    repo.delete_source_index(
                        site_id=index.site_id, source_type="media", source_id=int(key)
                    )
            setting = s.get(ServiceSetting, index.site_id)
            if setting is None:
                raise ValueError("Missing media scope")
            setting.config_json = host_revision(cfg, items)
            generation = setting.config_json["generation"]
            epochs = setting.config_json["host_epochs"]
        current = {
            str(k): digest
            for k, digest in s.execute(
                select(SiteKnowledgeChunk.source_id, SiteKnowledgeChunk.content_hash).where(
                    SiteKnowledgeChunk.site_id == index.site_id,
                    SiteKnowledgeChunk.source_type == "media",
                    SiteKnowledgeChunk.chunk_index == 0,
                    SiteKnowledgeChunk.embedding_model == VL_SPACE_ID,
                )
            )
        }
        pending = {
            int(k): f"auto_{epochs.get(k, generation)}_{k}"
            for k, v in items.items()
            if current.get(k) != v
        }
        media_projection.commit_changes(s, settings, index, changed)
        if not pending or settings.commercial_emergency_stop:
            return {"generation": generation, "missing": {}, "blocked": len(pending)}
        # SQL revocation survives projection failure. Do not consume a fresh
        # operation key while the replacement is still awaiting repair.
        index = _index(s, site)
        current_grant = _manifest(s, index)
        _require(current_grant.get("host_sync_v1") == scope)
        _require(current_grant["generation"] == generation and current_grant["items"] == items)
        try:
            media_projection.ready(s, settings, index, items)
        except ProviderExecutionError:
            return {"generation": generation, "missing": {}, "blocked": len(pending)}
        # Never replay an ambiguous or failed provider attempt on a timer.
        attempted = set(
            s.scalars(
                select(RunRecord.idempotency_key).where(
                    RunRecord.site_id == site,
                    RunRecord.idempotency_key.in_(
                        ["pixels_index_" + op for op in pending.values()]
                    ),
                )
            )
        )
        ready = {str(k): op for k, op in pending.items() if "pixels_index_" + op not in attempted}
        return {"generation": generation, "missing": ready, "blocked": len(pending) - len(ready)}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(16385)
        print(json.dumps(reconcile(get_settings(), _decode(raw))))
    except Exception:
        raise SystemExit("Media host reconciliation unavailable") from None
