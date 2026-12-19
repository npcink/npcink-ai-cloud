"""Trusted development host reconciliation. No HTTP entry, scheduler or provider calls."""

import json
import re
import sys
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import RunRecord, ServiceSetting, SiteKnowledgeChunk
from app.domain.site_knowledge.native_media import (
    VL_SPACE_ID,
    _index,
    _manifest,
    _require,
    _withdrawal_valid,
)
from app.domain.site_knowledge.repository import SiteKnowledgeRepository


def reconcile(settings: Settings, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Issue exact pins from the authorized host, never from a runtime request."""
    _require(
        settings.environment in {"development", "test"}
        and settings.site_knowledge_vector_backend == "postgres_json"
    )
    site, scope, expected, items = (snapshot[k] for k in ("site", "scope", "generation", "items"))
    _require(
        set(snapshot) == {"site", "scope", "generation", "items"}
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
        if expected != generation:
            # Recover a lost response without allowing an old request to mutate a newer grant.
            _require(expected == cfg.get("previous_generation"))
            return {"refresh": generation}
        repo = SiteKnowledgeRepository(s)
        previous = cfg["items"]
        epochs = cfg.get("host_epochs", {})
        if items != previous:
            for key, old in previous.items():
                if items.get(key) != old:
                    repo.delete_source_index(
                        site_id=index.site_id, source_type="media", source_id=int(key)
                    )
            generation = uuid4().hex
            # Editing a different attachment must not mint a new billing key for a failed one.
            epochs = {
                k: epochs.get(k, expected) if previous.get(k) == v else generation
                for k, v in items.items()
            }
            setting = s.get(ServiceSetting, index.site_id)
            if setting is None:
                raise ValueError("Missing media scope")
            setting.config_json = {
                **cfg,
                "items": items,
                "host_epochs": epochs,
                "generation": generation,
                "previous_generation": expected,
            }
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
        # Never replay an ambiguous or failed provider attempt on a timer.
        attempted = (
            set(
                s.scalars(
                    select(RunRecord.idempotency_key).where(
                        RunRecord.site_id == site,
                        RunRecord.idempotency_key.in_(
                            ["pixels_index_" + op for op in pending.values()]
                        ),
                    )
                )
            )
            if pending
            else set()
        )
        ready = {str(k): op for k, op in pending.items() if "pixels_index_" + op not in attempted}
        if settings.commercial_emergency_stop:
            ready = {}
        s.commit()
        return {"generation": generation, "missing": ready, "blocked": len(pending) - len(ready)}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(16385)
        _require(len(raw) <= 16384)
        print(json.dumps(reconcile(get_settings(), json.loads(raw))))
    except Exception:
        raise SystemExit("Media host reconciliation unavailable") from None
