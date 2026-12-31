"""Derived image vectors only. The locked SQL grant and chunks control visibility."""

from __future__ import annotations

import logging
import math
from collections.abc import Generator, Iterator
from itertools import batched
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.adapters.providers.base import ProviderExecutionError
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import ServiceSetting, Site, SiteKnowledgeChunk, SiteKnowledgeDocument
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    _escape_expr_string,
    _extract_hit_entity,
    native_backend,
    search_batches,
)
from app.domain.site_knowledge.backends import (
    ZillizCloudSiteKnowledgeBackend as Backend,
)
from app.domain.site_knowledge.vector_profile_contract import VL_DIMENSIONS, VL_SPACE_ID

COLLECTION = "native_media_qwen3_vl_4096_v1"
SECRET = Path("/run/secrets/native_media_milvus")
STATE = "media_projection_v1"
PAGE_SIZE = 100
FIELDS = [
    "site_id",
    "source_type",
    "post_type",
    "post_status",
    "post_id",
    "source_id",
    "chunk_index",
    "content_hash",
]


def _invalid() -> ProviderExecutionError:
    return ProviderExecutionError(
        "site_knowledge.index_not_ready", "Media projection unavailable", retryable=False
    )


def warm_native_sdk() -> None:
    """Move optional SDK import off the synchronous search path, never open a client."""
    from importlib import import_module

    from app.domain.site_knowledge.article_projection import SECRET as article_mount

    try:
        if SECRET.is_file() or article_mount.is_file():
            import_module("pymilvus")
    except Exception:
        # Optional development projection: leave errors to the existing request guard.
        return


def _backend(settings: Settings) -> Backend:
    try:
        return native_backend(settings, SECRET, "media_runtime", COLLECTION)
    except SiteKnowledgeBackendError:
        raise _invalid() from None


def _grant(session: Session, index: Site) -> ServiceSetting:
    row = session.get(ServiceSetting, index.site_id, with_for_update=True)
    if not row:
        raise _invalid()
    return row


def _rows(session: Session, index: Site, items: dict[str, str]) -> dict[int, SiteKnowledgeChunk]:
    statement = select(SiteKnowledgeChunk).where(
        SiteKnowledgeChunk.site_id == index.site_id,
        SiteKnowledgeChunk.source_type == "media",
        SiteKnowledgeChunk.post_type == "attachment",
        SiteKnowledgeChunk.post_status == "inherit",
    )
    statement = statement.options(defer(SiteKnowledgeChunk.embedding_json, raiseload=True))
    chunks = session.scalars(statement.execution_options(yield_per=PAGE_SIZE))
    rows = {}
    for row in chunks:
        if not row.content_hash or items.get(str(row.source_id)) != row.content_hash:
            continue
        if (
            row.embedding_model != VL_SPACE_ID
            or row.metadata_json != {"embedding_input": "image_pixels.v1"}
            or row.chunk_index != 0
            or row.post_id != row.source_id
            or row.source_id in rows
        ):
            raise _invalid()
        rows[row.source_id] = row
    return rows


def _chunk(row: SiteKnowledgeChunk) -> dict[str, Any]:
    v = row.embedding_json
    if not (
        isinstance(v, list)
        and len(v) == VL_DIMENSIONS
        and all(type(n) in (int, float) and -1 <= n <= 1 for n in v)
        and math.isclose(math.hypot(*v), 1, abs_tol=1e-5)
    ):
        raise _invalid()
    return dict(
        post_id=row.source_id,
        source_type="media",
        source_id=row.source_id,
        post_type="attachment",
        post_status="inherit",
        chunk_index=0,
        content_hash=row.content_hash,
        embedding=v,
        title="",
        url="",
        chunk_text="",
    )


def _filter(site: str) -> str:
    return (
        f'site_id == "{_escape_expr_string(site)}" and source_type == "media" '
        'and post_type == "attachment" and post_status == "inherit"'
    )


def _check(entities: Any, site: str, rows: dict[int, SiteKnowledgeChunk]) -> list[int]:
    if not isinstance(entities, list) or len(entities) != len(rows):
        raise _invalid()
    ids: list[int] = []
    for entity in entities:
        if not isinstance(entity, dict):
            raise _invalid()
        aid = entity.get("source_id")
        if (
            type(aid) is not int
            or aid not in rows
            or aid in ids
            or entity.get("site_id") != site
            or entity.get("source_type") != "media"
            or entity.get("post_type") != "attachment"
            or entity.get("post_status") != "inherit"
            or type(entity.get("post_id")) is not int
            or entity["post_id"] != aid
            or type(entity.get("chunk_index")) is not int
            or entity["chunk_index"] != 0
            or entity.get("content_hash") != rows[aid].content_hash
        ):
            raise _invalid()
        ids.append(aid)
    return ids


def _pages(
    site: str, rows: dict[int, SiteKnowledgeChunk]
) -> Iterator[tuple[str, dict[int, SiteKnowledgeChunk]]]:
    # Disjoint ranges cover gaps and both tails too: an unexpected Milvus row must fail closed.
    ids = sorted(rows)
    for offset in range(0, max(1, len(ids)), PAGE_SIZE):
        window = ids[offset : offset + PAGE_SIZE]
        expr = _filter(site)
        if offset:
            expr += f" and source_id > {ids[offset - 1]}"
        if offset + PAGE_SIZE < len(ids):
            expr += f" and source_id <= {window[-1]}"
        yield expr, {aid: rows[aid] for aid in window}


def _verify(backend: Backend, site: str, rows: dict[int, SiteKnowledgeChunk]) -> None:
    for expr, page in _pages(site, rows):
        try:
            entities = backend.client.query(
                collection_name=backend.collection,
                filter=expr,
                output_fields=FIELDS,
                limit=PAGE_SIZE + 1,
                consistency_level="Strong",
            )
        except Exception:
            raise _invalid() from None
        _check(entities, site, page)


def _empty(session: Session, site: str, settings: Settings) -> Backend:
    for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
        if session.scalar(select(model.id).where(model.site_id == site).limit(1)) is not None:
            raise _invalid()
    backend = _backend(settings)
    # Check the entire derived site, not only rows matching the current media schema.
    try:
        rows = backend.client.query(
            collection_name=backend.collection,
            filter=f'site_id == "{_escape_expr_string(site)}"',
            output_fields=["site_id"],
            limit=1,
            consistency_level="Strong",
        )
    except Exception:
        raise _invalid() from None
    if not isinstance(rows, list) or rows:
        raise _invalid()
    return backend


def ready(session: Session, settings: Settings, index: Site, items: dict[str, str]) -> Backend:
    grant = _grant(session, index)
    meta = grant.metadata_json or {}
    from app.domain.site_knowledge.native_media import managed_binding

    if managed_binding(settings, grant.config_json or {}) and not items and STATE not in meta:
        # Only the already authorized first request may initialize a truly empty scope.
        from app.domain.site_knowledge.native_media import _deployed, _manifest

        cfg = _manifest(session, index)
        _deployed(session, settings, cfg, "index")
        if cfg["items"]:
            raise _invalid()
        backend = _empty(session, index.site_id, settings)
        grant.metadata_json = {**meta, STATE: "ready"}
        session.flush()
        return backend
    if meta.get(STATE) != "ready":
        raise _invalid()
    backend = _backend(settings)
    _verify(backend, index.site_id, _rows(session, index, items))
    return backend


def mark_pending(grant: ServiceSetting, changed: set[int]) -> str:
    token = uuid4().hex
    meta = grant.metadata_json or {}
    grant.metadata_json = {**meta, STATE: token, "media_pending_ids": sorted(
        changed.union(meta.get("media_pending_ids", []))
    )}
    return token


def commit_changes(
    session: Session, settings: Settings, index: Site, changed: set[int],
    *, replacement: str | None = None,
) -> None:
    """Commit SQL even if Milvus is down. Concurrent changes force explicit repair."""
    if not changed:
        session.commit()
        return
    source = (index.metadata_json or {})["media_source_site"]
    session.flush()
    grant = _grant(session, index)
    meta = grant.metadata_json or {}
    token = mark_pending(grant, changed)
    session.commit()
    try:
        _project(settings, source, changed, token, meta.get(STATE) == (replacement or "ready"))
    except Exception:
        logging.getLogger(__name__).warning("Media projection pending repair")


def initialize_empty(settings: Settings, source: str) -> None:
    """Trusted host only: verify a new scope without deleting or repairing any rows."""
    from app.domain.site_knowledge.native_media import _index, _manifest, managed_binding

    if (
        settings.environment not in ("development", "test")
        or settings.site_knowledge_vector_backend not in {"postgres_json", "zilliz_cloud"}
    ):
        raise _invalid()
    with get_session(settings.database_url) as session:
        index = _index(session, source)
        if managed_binding(settings, _manifest(session, index)):
            raise _invalid()
        grant = _grant(session, index)
        meta = grant.metadata_json or {}
        if STATE in meta:
            raise _invalid()
        _empty(session, index.site_id, settings)
        grant.metadata_json = {**meta, STATE: "ready"}
        session.commit()


def rebuild(settings: Settings, source: str) -> None:
    """Explicit authorized host import/repair. No model, network fallback or new grant."""
    from app.domain.site_knowledge.native_media import MEDIA, _index, managed_binding

    if (
        settings.environment not in ("development", "test")
        or settings.site_knowledge_vector_backend not in {"postgres_json", "zilliz_cloud"}
    ):
        raise _invalid()
    with get_session(settings.database_url) as session:
        grant = _grant(session, _index(session, source))
        if managed_binding(settings, grant.config_json or {}):
            raise _invalid()
        if grant.setting_kind != MEDIA or not grant.enabled or grant.status != "ready":
            raise _invalid()
        token = uuid4().hex
        grant.metadata_json = {**(grant.metadata_json or {}), STATE: token}
        session.commit()
    _project(settings, source, None, token, True)


def repair_attachment(
    settings: Settings, source: str, *, generation: str, token: str, attachment: int
) -> None:
    """Trusted operator: replay one pending SQL projection, never a model call or rebuild."""
    if (settings.environment not in ("production", "development")
            or type(attachment) is not int or attachment <= 0
            or not generation or not isinstance(token, str) or len(token) != 32):
        raise _invalid()
    _project(settings, source, {attachment}, token, True, generation=generation)


def _project(
    settings: Settings, source: str, changed: set[int] | None, token: str, can_publish: bool,
    *, generation: str | None = None,
) -> None:
    from app.domain.site_knowledge.native_media import (
        MEDIA,
        _deployed,
        _index,
        _manifest,
        _manifest_valid,
        managed_binding,
    )

    if (settings.environment not in {"production", "development", "test"}
            or settings.site_knowledge_vector_backend not in {"postgres_json", "zilliz_cloud"}):
        raise _invalid()
    with get_session(settings.database_url) as session:
        index = _index(session, source)
        site = index.site_id
        grant = _grant(session, index)
        meta = grant.metadata_json or {}
        if grant.setting_kind != MEDIA or meta.get(STATE) != token:
            raise _invalid()
        if changed is None and (not grant.enabled or grant.status != "ready"):
            raise _invalid()
        cfg = grant.config_json or {}
        managed = managed_binding(settings, cfg)
        if managed and (
            changed is None or settings.site_knowledge_vector_backend != "zilliz_cloud"
        ):
            raise _invalid()
        if generation is not None and (
            not managed or cfg.get("generation") != generation
            or not grant.enabled
            or grant.status != "ready"
            or not changed
            or not changed.issubset(meta.get("media_pending_ids", []))
        ):
            raise _invalid()
        # Revocation must work even when the last item was removed or the grant disabled.
        if (
            not grant.enabled
            or grant.status != "ready"
            or (
                cfg.get("items") == {}
                and _manifest_valid({}, cfg.get("generation"), allow_empty=True)
            )
        ):
            rows = {}
        else:
            rows = _rows(session, index, _manifest(session, index)["items"])
        if generation is not None and changed:
            for aid in changed:
                if aid not in rows:
                    for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
                        if (
                            session.scalar(
                                select(model.id)
                                .where(
                                    model.site_id == site,
                                    model.source_type == "media",
                                    model.source_id == aid,
                                )
                                .limit(1)
                            )
                            is not None
                        ):
                            raise _invalid()
                if aid in rows and not any(published_pixels(session, index, cfg["items"], [aid])):
                    raise _invalid()
        if managed and changed and changed.intersection(rows):
            # A withdrawal may still delete after revocation, but cannot republish.
            _deployed(session, settings, dict(cfg), "index")
            if settings.commercial_emergency_stop:
                raise _invalid()
        backend = _backend(settings)

        def batches() -> Iterator[list[dict[str, Any]]]:
            affected = rows.keys() if changed is None else rows.keys() & changed
            for ids in batched(affected, PAGE_SIZE):
                batch = session.scalars(
                    select(SiteKnowledgeChunk)
                    .where(SiteKnowledgeChunk.id.in_([rows[aid].id for aid in ids]))
                    .execution_options(populate_existing=True)
                ).all()
                if len(batch) != len(ids):
                    raise _invalid()
                yield [_chunk(row) for row in batch]
                for row in batch:
                    session.expire(row, ["embedding_json"])

        if changed is None:
            # Validate every vector before destructive repair, without retaining the full corpus.
            for _ in batches():
                pass
            backend.delete_site_index(site)
        else:
            for aid in changed - rows.keys():
                backend.delete_source_index(site, "media", aid)
        for chunks in batches():
            backend.upsert_chunks(site_id=site, chunks=chunks)
        _verify(backend, site, rows)
        if can_publish:
            updated = {**meta, STATE: "ready"}
            updated.pop("media_pending_ids", None)
            grant.metadata_json = updated
            session.commit()


def search(
    session: Session,
    backend: Backend,
    index: Site,
    items: dict[str, str],
    vector: list[float],
    center: list[float] | None,
    *, published: set[int] | None = None,
) -> list[int]:
    from app.domain.site_knowledge.native_media import _rank_media

    if (_grant(session, index).metadata_json or {}).get(STATE) != "ready":
        raise _invalid()
    rows = _rows(session, index, items)
    queries = [vector]
    if center:
        queries.append([x - y for x, y in zip(vector, center, strict=True)])
    if any(len(q) != VL_DIMENSIONS or not 0 < math.hypot(*q) < math.inf for q in queries):
        raise _invalid()
    scores: list[list[tuple[float, int]]] = [[], []]
    for expr, page in _pages(index.site_id, rows):
        try:
            result = search_batches(
                backend,
                expression=expr,
                data=queries,
                limit=PAGE_SIZE + 1,
                output_fields=FIELDS,
                strong=True,
            )
        except SiteKnowledgeBackendError:
            raise _invalid() from None
        for batch, hits in enumerate(result):
            if len(hits) != len(page):
                raise _invalid()
            ids = _check([_extract_hit_entity(h) for h in hits], index.site_id, page)
            for aid, hit in zip(ids, hits, strict=True):
                score = hit.get("distance") if callable(getattr(hit, "get", None)) else None
                if (
                    score is None
                    or type(score) not in (float, int)
                    or not -1.00001 <= score <= 1.00001
                ):
                    raise _invalid()
                if published is None or aid in published:
                    scores[batch].append((score, aid))
    return _rank_media(*scores)


def published_pixels(
    session: Session, index: Site, items: dict[str, str], ids: list[int] | None = None,
) -> Generator[tuple[int, list[float]], None, None]:
    """One publication test for status, deduplication, preflight and hit visibility."""
    if not items:
        return
    c, d = SiteKnowledgeChunk, SiteKnowledgeDocument
    statement = select(c).join(d, (d.site_id == c.site_id) & (d.source_type == c.source_type)
                              & (d.source_id == c.source_id) & (d.content_hash == c.content_hash)
    ).where(
        c.site_id == index.site_id, c.source_type == "media", c.chunk_index == 0,
        c.post_id == c.source_id, d.post_id == c.source_id, c.embedding_model == VL_SPACE_ID,
        c.post_type == "attachment", d.post_type == "attachment",
        c.post_status == "inherit", d.post_status == "inherit",
    )
    if ids is not None:
        statement = statement.where(c.source_id.in_(ids))
    rows = session.scalars(statement.execution_options(yield_per=PAGE_SIZE, populate_existing=True))
    try:
        for row in rows:
            if items.get(str(row.source_id)) != row.content_hash:
                continue
            if row.metadata_json != {"embedding_input": "image_pixels.v1"}:
                raise _invalid()
            yield row.source_id, _chunk(row)["embedding"]
    finally:
        rows.close()
