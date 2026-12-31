"""Opt-in VL retrieval projection. SQL remains the publication and visibility authority."""

from __future__ import annotations

import logging
import math
import re
from hashlib import sha256
from pathlib import Path

from sqlalchemy import case, event, or_, select
from sqlalchemy.orm import Session, defer
from sqlalchemy.sql.elements import ColumnElement

from app.core.config import Settings
from app.core.models import RunRecord, Site, SiteKnowledgeDocument
from app.core.models import SiteKnowledgeChunk as Chunk
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.site_knowledge.article_embedding import (
    ARTICLE_SPACE,
    NEW_ARTICLE_POLICY,
    _configured_reader,
)
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    ZillizCloudSiteKnowledgeBackend,
    _escape_expr_string,
    _extract_hit_entity,
    native_backend,
    search_batches,
)
from app.domain.site_knowledge.vector_profile_contract import VL_DIMENSIONS, VL_SPACE_ID

COLLECTION = "native_articles_qwen3_vl_4096_v1"
PENDING = "article_projection_pending"


def _invalid() -> SiteKnowledgeBackendError:
    return SiteKnowledgeBackendError(
        "site_knowledge.index_not_ready", "Article projection not ready"
    )


# Never take an internal endpoint, database or credentials from a site, an Admin
# draft or a cloud provider slot. Only the isolated 119 service has this mount.
SECRET = Path("/run/secrets/native_article_milvus")


def _backend(settings: Settings) -> ZillizCloudSiteKnowledgeBackend:
    return native_backend(settings, SECRET, "article_runtime", COLLECTION)


def _stamp(row: Chunk) -> str:
    # No post text, title, URL or provider credentials in the projection.
    prefix = "page:" if row.source_type == "page" else ""
    data = f"{prefix}{row.embedding_model}:{row.content_hash}:{row.chunk_text}"
    return sha256(data.encode()).hexdigest()


def _scope(session: Session, source: str, binding: dict[str, str], *, lock: bool = False) -> Site:
    if not binding.get("index") or binding.get("retrieval") != "milvus":
        raise _invalid()
    site = session.get(Site, binding["index"], with_for_update=lock, populate_existing=True)

    try:
        reader = _configured_reader(session, source)
    except RuntimeErrorBase as exc:
        raise _invalid() from exc
    if (
        not site
        or not reader
        or (lock and not reader.incremental)
        or reader.binding != binding
        or reader.retrieval != "milvus"
        or not reader.owns_index(session, source)
    ):
        raise _invalid()
    return site


def policy_projection(settings: Settings, binding: dict[str, str]) -> bool:
    return (
        settings.environment == "production"
        or binding.get("deployment") == "production"
        or binding.get("policy") == NEW_ARTICLE_POLICY
    )


def _authorized_write(
    session: Session, settings: Settings, source: str, binding: dict[str, str]
) -> None:
    reader = _configured_reader(session, source)
    if (
        settings.commercial_emergency_stop
        or (
            settings.site_knowledge_vector_backend != "zilliz_cloud"
            and not (
                settings.environment == "test"
                and settings.site_knowledge_vector_backend == "postgres_json"
                and not policy_projection(settings, binding)
            )
        )
        or not reader
        or not reader.available_in(settings.environment)
        or reader.binding != binding
        or not reader.quote(session, source, sync=True)
    ):
        raise _invalid()


def prepare_write(
    session: Session, settings: Settings, source: str, binding: dict[str, str], *, publish: bool
) -> None:
    """Probe before dispatch; persist readiness only in the SQL publication transaction."""
    if (not policy_projection(settings, binding)
            or binding.get("deployment") != settings.environment):
        raise _invalid()
    site = _scope(session, source, binding, lock=True)
    _authorized_write(session, settings, source, binding)
    meta = site.metadata_json or {}
    if "milvus_manifest" in meta or PENDING in meta:
        ready(session, settings, source, binding).client.close()
        return
    _require_empty_sql(session, site.site_id)
    _require_empty_remote(_backend(settings), site.site_id)
    if publish:
        site.metadata_json = {**meta, "milvus_manifest": binding["manifest"], PENDING: []}
        session.flush()


def _require_empty_sql(session: Session, index: str) -> None:
    for model in (SiteKnowledgeDocument, Chunk):
        if (
            session.scalar(select(model.id).where(model.site_id == index).limit(1))
            is not None
        ):
            raise _invalid()


def _require_empty_remote(backend: ZillizCloudSiteKnowledgeBackend, index: str) -> None:
    try:
        rows = backend.client.query(
            collection_name=backend.collection,
            filter=f'site_id == "{_escape_expr_string(index)}"',
            output_fields=["site_id"],
            limit=1,
            consistency_level="Strong",
        )
    except Exception:
        raise _invalid() from None
    finally:
        backend.client.close()
    if not isinstance(rows, list) or rows:
        raise _invalid()


def verify_empty_search(
    session: Session, settings: Settings, source: str, binding: dict[str, str]
) -> None:
    """Missing model labels alone do not prove an empty, healthy projection."""
    index = require_ready(session, settings, source, binding).site_id
    _require_empty_sql(session, index)
    _require_empty_remote(_backend(settings), index)


def reconcile(
    session: Session, settings: Settings, source: str, binding: dict[str, str], post: int
) -> None:
    """Serialize projections against the current SQL version, never against a queued payload."""
    if type(post) is not int or post <= 0:
        raise _invalid()
    site = _scope(session, source, binding, lock=True)
    # New-site policies only admit Posts. Legacy scoped readers may explicitly
    # admit Pages, which share the same WordPress ID and revision fence.
    typed = (not policy_projection(settings, binding)
             and settings.environment in {"development", "test"})
    rows = list(
        session.scalars(
            select(Chunk)
            .where(
                Chunk.site_id == site.site_id,
                Chunk.source_type.in_(("post", "page") if typed else ("post",)),
                Chunk.source_id == post,
            )
            .order_by(Chunk.chunk_index)
        )
    )
    if policy_projection(settings, binding):
        meta = site.metadata_json or {}
        if binding.get("deployment") != settings.environment or post not in meta.get(PENDING, []):
            raise _invalid()
        if rows and meta.get("milvus_manifest") != binding["manifest"]:
            raise _invalid()
    if rows:
        # Repair can run long after SQL publication. Revocation blocks uploads,
        # but must not prevent deletion of a withdrawn document.
        _authorized_write(session, settings, source, binding)
    kind = rows[0].source_type if rows else None
    if kind == "page":
        reader = _configured_reader(session, source)
        meta = site.metadata_json or {}
        if (not reader or not reader.pages or not reader.available_in(settings.environment)
                or settings.site_knowledge_vector_backend != "zilliz_cloud"
                or meta.get("milvus_manifest") != binding["manifest"]
                or post not in meta.get(PENDING, [])):
            raise _invalid()
    chunks = []
    for i, row in enumerate(rows):
        vector = row.embedding_json
        if (
            row.post_id != post
            or row.chunk_index != i
            or row.post_type != kind or row.source_type != kind
            or row.post_status != "publish"
            or row.embedding_model != VL_SPACE_ID
            or not isinstance(vector, list)
            or len(vector) != VL_DIMENSIONS
            or not all(type(v) in (float, int) and math.isfinite(v) for v in vector)
            or not 0 < math.hypot(*vector) < math.inf
        ):
            raise _invalid()
        chunks.append(
            dict(
                post_id=post,
                post_type=kind,
                post_status="publish",
                chunk_index=i,
                content_hash=_stamp(row),
                embedding=vector,
                title="",
                url="",
                chunk_text="",
            )
        )
    backend = _backend(settings)
    if chunks:
        backend.upsert_chunks(site_id=site.site_id, chunks=chunks)
    if kind != "post":
        backend.delete_source_index(site.site_id, "post", post)
    if typed and kind != "page":
        backend.delete_source_index(site.site_id, "page", post)
    meta = dict(site.metadata_json or {})
    meta[PENDING] = [p for p in meta.get(PENDING, []) if p != post]
    if policy_projection(settings, binding) and not meta[PENDING] and "milvus_manifest" not in meta:
        # A withdrawal before the first publication proves neither import nor readiness.
        del meta[PENDING]
    site.metadata_json = meta
    session.flush()


def on_change(session: Session, settings: Settings, run: RunRecord, post: int) -> None:
    binding = (run.policy_json or {}).get(ARTICLE_SPACE, {})
    enabled = binding.get("retrieval") == "milvus"
    if not enabled:
        # A rollback revokes remote access. Remember edits/withdrawals for repair
        # without continuing to transmit after the operator disabled retrieval.
        index = binding.get("index")
        prior = (
            session.get(Site, index, with_for_update=True, populate_existing=True)
            if index
            else None
        )
        if not prior or PENDING not in (prior.metadata_json or {}):
            return
        prior_meta = dict(prior.metadata_json or {})
        prior_meta[PENDING] = sorted({*prior_meta[PENDING], post})
        prior.metadata_json = prior_meta
        session.flush()
        return
    if session.in_nested_transaction():
        raise _invalid()
    source = run.site_id
    site = _scope(session, source, binding, lock=True)
    meta = dict(site.metadata_json or {})
    meta[PENDING] = sorted({*meta.get(PENDING, []), post})
    site.metadata_json = meta
    session.flush()
    transaction = session.get_transaction()
    engine = session.get_bind().engine

    @event.listens_for(session, "after_commit", once=True)
    def project(committed: Session) -> None:
        if committed.get_transaction() is not transaction or committed.in_nested_transaction():
            return
        try:
            with Session(engine) as fresh, fresh.begin():
                reconcile(fresh, settings, source, binding, post)
        except Exception:
            # SQL is already durable. Leave the marker for explicit repair, never rebill.
            logging.getLogger(__name__).warning("Native article projection pending repair")


def search_binding(run: RunRecord | None, *, native: bool) -> dict[str, str] | None:
    """The admitted article search route, not evidence of a completed RPC."""
    if not native or run is None:
        return None
    binding = (run.policy_json or {}).get(ARTICLE_SPACE)
    if isinstance(binding, dict) and binding.get("retrieval") == "milvus":
        return binding
    return None


def require_ready(
    session: Session, settings: Settings, source: str, binding: dict[str, str]
) -> Site:
    if policy_projection(settings, binding) and binding.get("deployment") != settings.environment:
        raise _invalid()
    site = _scope(session, source, binding)
    # A successful incremental write is not proof of a verified initial import.
    meta = site.metadata_json or {}
    if meta.get("milvus_manifest") != binding["manifest"] or meta.get(PENDING) != []:
        raise _invalid()
    return site


def ready(
    session: Session, settings: Settings, source: str, binding: dict[str, str]
) -> ZillizCloudSiteKnowledgeBackend:
    require_ready(session, settings, source, binding)
    return _backend(settings)


def candidates(
    session: Session,
    backend: ZillizCloudSiteKnowledgeBackend,
    index: str,
    vector: list[float],
    query: str,
    pairs: list[tuple[str, str]],
    current_post_id: int = 0,
    *,
    kinds: tuple[str, ...] = ("post",),
) -> tuple[list[Chunk], dict[int, float]]:
    if len(vector) != VL_DIMENSIONS or not 0 < math.hypot(*vector) < math.inf:
        raise _invalid()
    exclude = f" and post_id != {current_post_id}" if current_post_id > 0 else ""
    if not kinds or not set(kinds) <= {"post", "page"}:
        raise _invalid()
    scope = " or ".join(
        f'(source_type == "{kind}" and post_type == "{kind}")' for kind in kinds
    )
    result = search_batches(
        backend,
        data=[vector],
        limit=80,
        strong=True,
        expression=f'site_id == "{_escape_expr_string(index)}" and ({scope}) '
        'and post_status == "publish"' + exclude,
        output_fields=["site_id", "post_id", "source_id", "chunk_index", "content_hash"],
    )
    scores = {}
    for hit in result[0]:
        entity = _extract_hit_entity(hit)
        if entity.get("site_id") != index or not callable(getattr(hit, "get", None)):
            raise _invalid()
        post, chunk = entity.get("post_id"), entity.get("chunk_index")
        score = hit.get("distance")
        if (
            type(post) is not int
            or post <= 0
            or type(entity.get("source_id")) is not int
            or entity["source_id"] != post
            or type(chunk) is not int
            or chunk < 0
            or type(score) not in (float, int)
            or not -1.00001 <= score <= 1.00001
            or (post, chunk) in scores
            or not isinstance(entity.get("content_hash"), str)
        ):
            raise _invalid()
        scores[post, chunk] = (entity["content_hash"], max(0.0, min(1.0, (score + 1) / 2)))
    # Only SQL can supply the text passed to ranking. Stale/withdrawn hits never qualify.
    eligible = (
        select(Chunk)
        .where(
            Chunk.site_id == index,
            Chunk.source_type.in_(kinds),
            Chunk.post_type == Chunk.source_type,
            Chunk.post_status == "publish",
            Chunk.source_id == Chunk.post_id,
            Chunk.embedding_model == VL_SPACE_ID,
        )
        .options(defer(Chunk.embedding_json, raiseload=True))
        .execution_options(populate_existing=True)
    )
    if current_post_id > 0:
        eligible = eligible.where(Chunk.post_id != current_post_id)
    rows = list(session.scalars(eligible.where(Chunk.post_id.in_({k[0] for k in scores}))))
    matched = [r for r in rows if scores.get((r.post_id, r.chunk_index), ("",))[0] == _stamp(r)]
    if not matched:
        if session.scalar(eligible.limit(1)) is not None:
            raise _invalid()
        return [], {}
    values = {r.id: scores[r.post_id, r.chunk_index][1] for r in matched}
    # Preserve exact and ordered lexical candidates outside ANN, without a full vector scan.
    extra = list(
        session.scalars(
            eligible.where(~Chunk.id.in_(values.keys()), _lexical_match(query, pairs))
            .order_by(Chunk.indexed_at.desc(), Chunk.id)
            .limit(16)
        )
    )
    if extra:
        values.update({row.id: 0.0 for row in extra})
    return matched + extra, values


def _lexical_match(query: str, pairs: list[tuple[str, str]]) -> ColumnElement[bool]:
    # A Han substring needs no case folding. Only guard when every alternative
    # requires it in the same field, then apply the original escaped predicates.
    anchor = ""
    if pairs:
        for term in pairs[0]:
            if (
                re.fullmatch(r"[\u4e00-\u9fff]+", term)
                and term in query
                and all(term in left or term in right for left, right in pairs)
            ):
                anchor = term
                break
    fields = []
    for field in (Chunk.title, Chunk.chunk_text):
        clauses = [field.icontains(query, autoescape=True)]
        for left, right in pairs:
            clauses.append(
                field.icontains(left, autoescape=True) & field.icontains(right, autoescape=True)
            )
        matched = or_(*clauses)
        fields.append(
            case((field.contains(anchor, autoescape=True), matched), else_=False)
            if anchor else matched
        )
    return or_(*fields)
