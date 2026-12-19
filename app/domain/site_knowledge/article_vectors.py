"""One host grant, one bounded numeric working set. Never cache article visibility."""

from __future__ import annotations

import math
from array import array
from datetime import datetime
from threading import Lock
from typing import Any

from sqlalchemy import Row, select
from sqlalchemy.orm import Session

from app.core.models import SiteKnowledgeChunk as Chunk
from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
from app.domain.site_knowledge.vector_profile_contract import VL_DIMENSIONS, VL_SPACE_ID

# Repository refresh deletes old chunks and inserts new ones. Include the revision
# as well as the PK so even SQLite reusing an ID cannot alias an earlier document.
Revision = tuple[str, str, int, int, int, datetime, str]


def _revision(row: Chunk | Row[Any]) -> Revision:
    return (
        row.site_id,
        row.embedding_model,
        row.id,
        row.source_id,
        row.chunk_index,
        row.indexed_at,
        row.content_hash,
    )


def _invalid() -> SiteKnowledgeBackendError:
    return SiteKnowledgeBackendError("site_knowledge.index_not_ready", "Article index changed")


class ArticleVectors:
    def __init__(self) -> None:
        self._lock = Lock()
        self._rows: dict[Revision, tuple[array[float], float]] = {}

    def scores(
        self, session: Session, site_id: str, chunks: list[Chunk], query: list[float]
    ) -> dict[int, float]:
        norm = math.hypot(*query)
        if len(query) != VL_DIMENSIONS or not norm or not math.isfinite(norm):
            raise _invalid()
        keys = set()
        for chunk in chunks:
            if (
                chunk.site_id != site_id
                or chunk.embedding_model != VL_SPACE_ID
                or chunk.source_type != "post"
                or chunk.post_type != "post"
                or chunk.post_status != "publish"
                or chunk.source_id != chunk.post_id
            ):
                raise _invalid()
            keys.add(_revision(chunk))
        with self._lock:
            active = {k: self._rows[k] for k in keys if k in self._rows}
            missing = keys - active.keys()
            if missing:
                statement = (
                    select(
                        Chunk.site_id,
                        Chunk.embedding_model,
                        Chunk.id,
                        Chunk.source_id,
                        Chunk.chunk_index,
                        Chunk.indexed_at,
                        Chunk.content_hash,
                        Chunk.embedding_json,
                    )
                    .where(
                        Chunk.site_id == site_id,
                        Chunk.embedding_model == VL_SPACE_ID,
                        Chunk.source_type == "post",
                        Chunk.post_type == "post",
                        Chunk.post_status == "publish",
                        Chunk.id.in_([k[2] for k in missing]),
                    )
                    .execution_options(yield_per=32)
                )
                for row in session.execute(statement):
                    key = _revision(row)
                    values = row.embedding_json
                    if (
                        key not in missing
                        or not isinstance(values, list)
                        or len(values) != VL_DIMENSIONS
                    ):
                        raise _invalid()
                    try:
                        vector = array("d", values)
                    except (TypeError, ValueError, OverflowError) as exc:
                        raise _invalid() from exc
                    length = math.hypot(*vector)
                    if not length or not math.isfinite(length):
                        raise _invalid()
                    active[key] = (vector, length)
                if len(active) != len(keys):
                    raise _invalid()
            self._rows = active
        return {
            key[2]: max(0.0, min(1.0, (math.sumprod(query, v) / (norm * n) + 1.0) / 2.0))
            for key, (v, n) in active.items()
        }
