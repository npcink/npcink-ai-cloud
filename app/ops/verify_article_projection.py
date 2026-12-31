"""One-shot trusted host check for a drained, isolated development article index.

No import or repair. Only post-only indexes with complete Worker receipts
are eligible. Keep writers stopped until commit: SQL cannot lock an external RPC.
"""

from __future__ import annotations

import math
from numbers import Real
from struct import pack

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import RunRecord, ServiceSetting, Site
from app.core.models import SiteKnowledgeChunk as Chunk
from app.core.models import SiteKnowledgeDocument as Document
from app.domain.site_knowledge import article_projection as projection
from app.domain.site_knowledge.article_embedding import (
    ARTICLE_SPACE,
    ArticleEmbeddingGrant,
    reader_key,
)
from app.domain.site_knowledge.backends import _escape_expr_string
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.vector_profile_contract import VL_DIMENSIONS, VL_SPACE_ID

# One bounded strong read, never a sample or an ANN top-k. Reject larger sites.
_MAX_CHUNKS = 256


def _require(value: object) -> None:
    if not value:
        raise projection._invalid()


def _vector(values: object) -> bytes:
    # PyMilvus returns list[np.float32]; SQL stores double precision JSON numbers.
    if (
        not isinstance(values, list)
        or len(values) != VL_DIMENSIONS
        or not all(
            isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v) for v in values
        )
        or not math.hypot(*values)
    ):
        raise projection._invalid()
    try:
        return pack(f"<{VL_DIMENSIONS}f", *values)
    except (OverflowError, ValueError):
        raise projection._invalid() from None


def _published(session: Session, site: Site, grant: ArticleEmbeddingGrant) -> dict[str, Chunk]:
    versions = (site.metadata_json or {}).get("article_revisions")
    if not isinstance(versions, dict) or not 0 < len(versions) <= _MAX_CHUNKS:
        raise projection._invalid()
    docs = session.scalars(
        select(Document)
        .where(Document.site_id == site.site_id)
        .limit(_MAX_CHUNKS + 1)
        .with_for_update()
    ).all()
    _require(len(docs) == len(versions) and {str(d.post_id) for d in docs} == set(versions))
    expected: dict[tuple[int, int], str] = {}
    for doc in docs:
        n = (doc.metadata_json or {}).get("chunk_count")
        rev = versions[str(doc.post_id)]
        if type(n) is not int:
            raise projection._invalid()
        _require(
            doc.source_type == doc.post_type == "post"
            and doc.post_status == "publish"
            and doc.source_id == doc.post_id > 0
            and doc.content_hash
            and doc.last_sync_run_id
            and 0 < n <= _MAX_CHUNKS - len(expected)
            and type(rev) is int
            and rev > 0
        )
        run = session.get(RunRecord, doc.last_sync_run_id, with_for_update=True)
        if not run or run.site_id != grant.site_id or run.account_id != site.account_id:
            raise projection._invalid()
        policy = run.policy_json or {}
        sync = (run.result_json or {}).get("sync") or {}
        if not isinstance(sync, dict) or not isinstance(policy, dict):
            raise projection._invalid()
        revision = policy.get("article_revision")
        _require(
            isinstance(revision, list)
            and all(type(part) is int for part in revision)
            and run.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY
            and run.status == "succeeded"
            and policy.get(ARTICLE_SPACE) == grant.binding
            and revision == [doc.post_id, rev]
            and all(
                type(sync.get(key)) is int and sync[key] == value
                for key, value in (
                    ("indexed_documents", 1),
                    ("indexed_chunks", n),
                    ("truncated_documents", 0),
                    ("failed_documents", 0),
                )
            )
        )
        for i in range(n):
            expected[doc.post_id, i] = doc.content_hash
    chunks = session.scalars(
        select(Chunk)
        .where(Chunk.site_id == site.site_id)
        .limit(len(expected) + 1)
        .with_for_update()
    ).all()
    result = {}
    for c in chunks:
        _require(
            c.source_type == c.post_type == "post"
            and c.post_status == "publish"
            and c.post_id == c.source_id
            and c.embedding_model == VL_SPACE_ID
            and c.chunk_text
            and expected.pop((c.post_id, c.chunk_index), None) == c.content_hash
        )
        result[f"{site.site_id}:post:{c.post_id}:{c.chunk_index}"] = c
    _require(not expected)
    return result


def _compare(settings: Settings, index: str, rows: dict[str, Chunk]) -> None:
    backend = projection._backend(settings)
    expr = f'site_id == "{_escape_expr_string(index)}"'
    fields = [
        "id",
        "vector",
        "site_id",
        "post_id",
        "source_id",
        "parent_post_id",
        "chunk_index",
        "source_type",
        "post_type",
        "post_status",
        "content_hash",
        "title",
        "url",
        "chunk_text",
    ]
    try:
        try:
            count = backend.client.query(
                collection_name=projection.COLLECTION,
                filter=expr,
                output_fields=["count(*)"],
                consistency_level="Strong",
                timeout=settings.site_knowledge_zilliz_timeout_seconds,
            )
            _require(
                isinstance(count, list)
                and len(count) == 1
                and isinstance(count[0], dict)
                and type(count[0].get("count(*)")) is int
                and count[0]["count(*)"] == len(rows)
            )
            hits = backend.client.query(
                collection_name=projection.COLLECTION,
                filter=expr,
                output_fields=fields,
                consistency_level="Strong",
                timeout=settings.site_knowledge_zilliz_timeout_seconds,
                limit=len(rows) + 1,
            )
        finally:
            backend.client.close()
    except Exception:
        raise projection._invalid() from None
    _require(isinstance(hits, list) and len(hits) == len(rows))
    for hit in hits:
        if not isinstance(hit, dict) or not isinstance(hit.get("id"), str):
            raise projection._invalid()
        c = rows.pop(hit["id"], None)
        if not c:
            raise projection._invalid()
        _require(
            hit.get("site_id") == index
            and hit.get("post_status") == "publish"
            and hit.get("source_type") == hit.get("post_type") == "post"
            and all(
                type(hit.get(k)) is int and hit[k] == c.post_id
                for k in ("post_id", "source_id", "parent_post_id")
            )
            and type(hit.get("chunk_index")) is int
            and hit["chunk_index"] == c.chunk_index
            and hit.get("content_hash") == projection._stamp(c)
            and all(hit.get(k) == "" for k in ("title", "url", "chunk_text"))
            and _vector(hit.get("vector")) == _vector(c.embedding_json)
        )
    _require(not rows)


def verify_and_register(
    settings: Settings, *, expected: ArticleEmbeddingGrant, account_id: str
) -> None:
    """Register only an already bound, unverified projection; never enable a reader."""
    source = expected.site_id
    _require(
        settings.environment in ("development", "test")
        and not settings.commercial_emergency_stop
        and settings.site_knowledge_vector_backend == "zilliz_cloud"
        and source
        and account_id
        and expected.managed
        and expected.available_in(settings.environment)
        and expected.retrieval == "milvus"
        and expected.incremental
    )
    with get_session(settings.database_url) as db, db.begin():
        begin_sqlite_write(db)
        db.get(ServiceSetting, reader_key(source), with_for_update=True)
        db.get(Site, source, with_for_update=True)
        site = projection._scope(db, source, expected.binding, lock=True)
        meta = dict(site.metadata_json or {})
        _require(
            site.account_id == account_id
            and meta.get(projection.PENDING) == []
            and "milvus_manifest" not in meta
            and expected.quote(db, source, sync=True)
        )
        _require(
            db.scalar(
                select(RunRecord.run_id)
                .where(
                    RunRecord.site_id == source,
                    RunRecord.status.not_in(("succeeded", "failed", "canceled")),
                )
                .limit(1)
            )
            is None
        )
        _compare(settings, site.site_id, _published(db, site, expected))
        site = projection._scope(db, source, expected.binding, lock=True)
        _require(
            site.account_id == account_id
            and site.metadata_json == meta
            and expected.quote(db, source, sync=True)
        )
        site.metadata_json = {**meta, "milvus_manifest": expected.manifest}
