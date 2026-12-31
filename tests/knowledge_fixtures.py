"""Offline fixtures: exact single-change inputs and explicit historical SQL rows."""

from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.service import _normalize_public_document


def article_change(doc, revision=1):
    text = doc["content_excerpt"]
    source = {key: doc[key] for key in (
        "post_id", "post_type", "post_status", "title", "content_excerpt", "url",
    )}
    source["modified_gmt"] = doc.get("modified_gmt", "2026-12-23 00:00:00")
    source["taxonomies"] = {"category": [], "post_tag": [], **doc.get("taxonomies", {})}
    source["delivery_evidence"] = doc.get("delivery_evidence", dict(
        contract_version="site_knowledge_delivery_evidence.v1",
        projection_version="wordpress_public_text_bytes.v3",
        length_basis="sanitized_public_text_before_byte_limit",
        source_bytes=len(text.encode()), source_chars=len(text), delivered_bytes=len(text.encode()),
        delivered_chars=len(text), max_bytes=48000, truncated=False,
    ))
    return dict(
        contract_version="native_article_change.v1", source_revision=revision,
        index_surface="wordpress_native_articles_v1", sync_mode="refresh",
        post_ids=[doc["post_id"]], withdrawn_post_ids=[], documents=[source],
        write_posture="suggestion_only", direct_wordpress_write=False,
    )


def seed_historical(service, site_id, docs):
    """Pre-existing rows for read/reconciliation tests, not a successful sync."""
    for doc in docs:
        row = _normalize_public_document(doc)
        assert row is not None
        assert service.embedding_provider_id in ("fixture", "deterministic")
        fixture = service.embedding_provider_id == "fixture"
        chunks = service._build_chunks(
            row, site_id=site_id, run_id="history", ability_name=SITE_KNOWLEDGE_SYNC_ABILITY,
            defer_embedding=fixture,
        )
        if fixture:
            for chunk in chunks:
                chunk["embedding"] = [0.25] * service.embedding_dimensions
        assert chunks
        service.repository.upsert_document_with_chunks(
            site_id=site_id, run_id="history", chunks=chunks,
            metadata={key: row[key] for key in (
                "content_truncated", "delivery_evidence", "delivery_truncated", "excerpt",
                "source_content_chars", "indexed_content_chars", "taxonomies",
            )},
            **{key: row[key] for key in (
                "post_id", "source_type", "source_id", "parent_post_id", "post_type",
                "post_status", "title", "url", "modified_gmt", "content_hash",
            )},
        )


class HistoricalVectorHits:
    """Offline read-only hits for pre-existing fixture rows, without a live index."""

    def __init__(self, session):
        self.session = session

    def search(self, *, site_id, query_embedding, post_types, statuses, source_types,
               current_post_id, limit):
        from math import hypot, sumprod

        from sqlalchemy import select

        from app.core.models import SiteKnowledgeChunk as Chunk
        from app.domain.site_knowledge.backends import VectorSearchHit

        statement = select(Chunk).where(Chunk.site_id == site_id, Chunk.post_status.in_(statuses))
        if source_types:
            statement = statement.where(Chunk.source_type.in_(source_types))
        if post_types:
            statement = statement.where(Chunk.post_type.in_(post_types))
        if current_post_id > 0:
            statement = statement.where(Chunk.post_id != current_post_id)
        hits = []
        for row in self.session.scalars(statement):
            vector = row.embedding_json
            score = sumprod(vector, query_embedding) / (hypot(*vector) * hypot(*query_embedding))
            hits.append(VectorSearchHit(
                row.post_id, row.source_type, row.source_id, row.parent_post_id or 0,
                row.chunk_index, row.post_type, row.post_status, row.title, row.url,
                row.chunk_text, min(1.0, max(0.0, (score + 1) / 2)),
            ))
        return sorted(hits, key=lambda h: (-h.score, h.post_id, h.chunk_index))[:limit]
