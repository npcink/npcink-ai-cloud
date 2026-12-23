from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, delete, func, select, tuple_, update
from sqlalchemy.orm import Session, defer

from app.core.db import begin_sqlite_write
from app.core.models import Account, RunRecord, Site, SiteKnowledgeChunk, SiteKnowledgeDocument
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_STALE_POST_STATUS


def _coverage_scope(model: Any, site_id: str, text_site: str) -> Any:
    """Select a single authoritative partition per source, never every account sibling."""
    if not text_site or text_site == site_id:
        return model.site_id == site_id
    text = model.source_type.in_(("post", "page"))
    return ((model.site_id == text_site) & text) | ((model.site_id == site_id) & ~text)


class SiteKnowledgeRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _rowcount(self, result: object) -> int:
        return int(getattr(result, "rowcount", 0) or 0)

    def media_source_ids(self, site_id: str, *, after_source_id: int, limit: int) -> list[int]:
        """Include orphan SQL chunks and stale rows; no content or external-vector read."""
        queries = [
            select(model.source_id).where(
                model.site_id == site_id,
                model.source_type == "media",
                model.source_id > after_source_id,
            )
            for model in (SiteKnowledgeDocument, SiteKnowledgeChunk)
        ]
        identities = queries[0].union(queries[1]).subquery()
        return list(self.session.scalars(
            select(identities.c.source_id).order_by(identities.c.source_id).limit(limit)
        ))

    def delete_site_index(self, site_id: str) -> int:
        chunk_result = self.session.execute(
            delete(SiteKnowledgeChunk).where(SiteKnowledgeChunk.site_id == site_id)
        )
        document_result = self.session.execute(
            delete(SiteKnowledgeDocument).where(SiteKnowledgeDocument.site_id == site_id)
        )
        self.session.flush()
        return self._rowcount(chunk_result) + self._rowcount(document_result)

    def delete_post_indexes(self, site_id: str, post_ids: list[int]) -> int:
        normalized_post_ids = [post_id for post_id in post_ids if post_id > 0]
        if not normalized_post_ids:
            return 0
        chunk_result = self.session.execute(
            delete(SiteKnowledgeChunk).where(
                SiteKnowledgeChunk.site_id == site_id,
                SiteKnowledgeChunk.post_id.in_(normalized_post_ids),
            )
        )
        comment_chunk_result = self.session.execute(
            delete(SiteKnowledgeChunk).where(
                SiteKnowledgeChunk.site_id == site_id,
                SiteKnowledgeChunk.parent_post_id.in_(normalized_post_ids),
            )
        )
        document_result = self.session.execute(
            delete(SiteKnowledgeDocument).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.post_id.in_(normalized_post_ids),
            )
        )
        comment_document_result = self.session.execute(
            delete(SiteKnowledgeDocument).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.parent_post_id.in_(normalized_post_ids),
            )
        )
        self.session.flush()
        return (
            self._rowcount(chunk_result)
            + self._rowcount(comment_chunk_result)
            + self._rowcount(document_result)
            + self._rowcount(comment_document_result)
        )

    def delete_source_index(
        self,
        *,
        site_id: str,
        source_type: str,
        source_id: int,
    ) -> int:
        chunk_result = self.session.execute(
            delete(SiteKnowledgeChunk).where(
                SiteKnowledgeChunk.site_id == site_id,
                SiteKnowledgeChunk.source_type == source_type,
                SiteKnowledgeChunk.source_id == source_id,
            )
        )
        document_result = self.session.execute(
            delete(SiteKnowledgeDocument).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.source_type == source_type,
                SiteKnowledgeDocument.source_id == source_id,
            )
        )
        self.session.flush()
        return self._rowcount(chunk_result) + self._rowcount(document_result)

    def has_other_post_root(self, *, site_id: str, source_type: str, source_id: int) -> bool:
        """Comments have a numeric parent only; do not guess between post and page."""
        other_type = "page" if source_type == "post" else "post"
        for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
            if (
                self.session.scalar(
                    select(model.source_id)
                    .where(
                        model.site_id == site_id,
                        model.source_type == other_type,
                        model.source_id == source_id,
                    )
                    .limit(1)
                )
                is not None
            ):
                return True
        return False

    def associated_comment_ids(self, *, site_id: str, parent_post_id: int) -> list[int]:
        # Include orphan chunks: document-only enumeration is not physical cleanup.
        identities: set[int] = set()
        for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
            identities.update(
                self.session.scalars(
                    select(model.source_id).where(
                        model.site_id == site_id,
                        model.source_type == "comment",
                        model.parent_post_id == parent_post_id,
                    )
                )
            )
        return sorted(identities)

    def source_presence(
        self, *, site_id: str, source_items: list[tuple[str, int]], text_site: str = ""
    ) -> list[dict[str, Any]]:
        """Physical SQL storage only. No vector read or WordPress-publicity claim."""
        parents = [
            source_id for source_type, source_id in source_items if source_type in ("post", "page")
        ]
        counts: list[dict[tuple[str, int], tuple[int, int]]] = []
        associated: list[dict[int, int]] = []
        for model in (SiteKnowledgeDocument, SiteKnowledgeChunk):
            rows = self.session.execute(
                select(
                    model.source_type,
                    model.source_id,
                    func.count(),
                    func.sum(case((model.post_status == "publish", 1), else_=0)),
                )
                .where(
                    _coverage_scope(model, site_id, text_site),
                    tuple_(model.source_type, model.source_id).in_(source_items),
                )
                .group_by(model.source_type, model.source_id)
            ).all()
            counts.append({(row[0], row[1]): (int(row[2]), int(row[3])) for row in rows})
            linked = (
                self.session.execute(
                    select(model.parent_post_id, func.count())
                    .where(
                        model.site_id == site_id,
                        model.source_type == "comment",
                        model.parent_post_id.in_(parents),
                    )
                    .group_by(model.parent_post_id)
                ).all()
                if parents
                else []
            )
            associated.append({int(row[0]): int(row[1]) for row in linked})
        return [
            {
                "source_type": source_type,
                "source_id": source_id,
                "document_present": counts[0].get((source_type, source_id), (0, 0))[0] > 0,
                "stored_chunk_count": counts[1].get((source_type, source_id), (0, 0))[0],
                "public_document_present": counts[0].get((source_type, source_id), (0, 0))[1] > 0,
                "public_chunk_count": counts[1].get((source_type, source_id), (0, 0))[1],
                "associated_comment_document_count": associated[0].get(source_id, 0)
                if source_type in ("post", "page")
                else 0,
                "associated_comment_stored_chunk_count": associated[1].get(source_id, 0)
                if source_type in ("post", "page")
                else 0,
            }
            for source_type, source_id in source_items
        ]

    def list_public_source_types(self, site_id: str) -> list[str]:
        return [
            str(source_type)
            for source_type in self.session.scalars(
                select(SiteKnowledgeDocument.source_type)
                .where(
                    SiteKnowledgeDocument.site_id == site_id,
                    SiteKnowledgeDocument.post_status == "publish",
                )
                .distinct()
                .order_by(SiteKnowledgeDocument.source_type.asc())
            )
            if str(source_type or "").strip()
        ]

    def mark_unmanifested_sources_stale(
        self,
        site_id: str,
        *,
        keep_sources: set[tuple[str, int]],
        source_types: set[str],
    ) -> int:
        """Mark still-public documents absent from a completed sync manifest stale.

        Only source types that the manifest actually delivered are considered,
        so indexes holding source kinds the manifest never covers are left
        untouched. Rows keep their content: the stale marker removes them from
        every public-status-filtered read path while preserving audit evidence.
        """
        normalized_source_types = sorted(
            {
                str(source_type or "").strip()
                for source_type in source_types
                if str(source_type or "").strip()
            }
        )
        if not normalized_source_types:
            return 0
        stale_ids_by_type: dict[str, list[int]] = {}
        for source_type, source_id in self.session.execute(
            select(SiteKnowledgeDocument.source_type, SiteKnowledgeDocument.source_id).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.post_status == "publish",
                SiteKnowledgeDocument.source_type.in_(normalized_source_types),
            )
        ).all():
            normalized_type = str(source_type or "")
            try:
                normalized_id = int(source_id)
            except (TypeError, ValueError):
                continue
            if (normalized_type, normalized_id) in keep_sources:
                continue
            stale_ids_by_type.setdefault(normalized_type, []).append(normalized_id)
        for source_type, source_ids in stale_ids_by_type.items():
            for offset in range(0, len(source_ids), 500):
                source_id_slice = source_ids[offset : offset + 500]
                self.session.execute(
                    update(SiteKnowledgeDocument)
                    .where(
                        SiteKnowledgeDocument.site_id == site_id,
                        SiteKnowledgeDocument.source_type == source_type,
                        SiteKnowledgeDocument.source_id.in_(source_id_slice),
                        SiteKnowledgeDocument.post_status == "publish",
                    )
                    .values(post_status=SITE_KNOWLEDGE_STALE_POST_STATUS)
                )
                self.session.execute(
                    update(SiteKnowledgeChunk)
                    .where(
                        SiteKnowledgeChunk.site_id == site_id,
                        SiteKnowledgeChunk.source_type == source_type,
                        SiteKnowledgeChunk.source_id.in_(source_id_slice),
                    )
                    .values(post_status=SITE_KNOWLEDGE_STALE_POST_STATUS)
                )
        self.session.flush()
        return sum(len(source_ids) for source_ids in stale_ids_by_type.values())

    def upsert_document_with_chunks(
        self,
        *,
        site_id: str,
        post_id: int,
        source_type: str,
        source_id: int,
        parent_post_id: int | None,
        post_type: str,
        post_status: str,
        title: str,
        url: str,
        modified_gmt: str,
        content_hash: str,
        run_id: str,
        metadata: dict[str, Any] | None = None,
        chunks: list[dict[str, Any]],
    ) -> None:
        now = datetime.now(UTC)
        document_metadata = metadata if isinstance(metadata, dict) else {}
        document = self.session.scalar(
            select(SiteKnowledgeDocument).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.source_type == source_type,
                SiteKnowledgeDocument.source_id == source_id,
            )
        )
        if document is None:
            document = SiteKnowledgeDocument(
                site_id=site_id,
                post_id=post_id,
                source_type=source_type,
                source_id=source_id,
                parent_post_id=parent_post_id,
                post_type=post_type,
                post_status=post_status,
                title=title,
                url=url,
                modified_gmt=modified_gmt,
                content_hash=content_hash,
                last_sync_run_id=run_id,
                metadata_json=document_metadata,
                last_indexed_at=now,
            )
            self.session.add(document)
        else:
            document.post_type = post_type
            document.source_type = source_type
            document.source_id = source_id
            document.parent_post_id = parent_post_id
            document.post_status = post_status
            document.title = title
            document.url = url
            document.modified_gmt = modified_gmt
            document.content_hash = content_hash
            document.last_sync_run_id = run_id
            document.metadata_json = document_metadata
            document.last_indexed_at = now

        self.session.execute(
            delete(SiteKnowledgeChunk).where(
                SiteKnowledgeChunk.site_id == site_id,
                SiteKnowledgeChunk.source_type == source_type,
                SiteKnowledgeChunk.source_id == source_id,
            )
        )
        for chunk in chunks:
            metadata = chunk.get("metadata")
            self.session.add(
                SiteKnowledgeChunk(
                    site_id=site_id,
                    post_id=post_id,
                    source_type=source_type,
                    source_id=source_id,
                    parent_post_id=parent_post_id,
                    chunk_index=int(chunk["chunk_index"]),
                    post_type=post_type,
                    post_status=post_status,
                    title=title,
                    url=url,
                    chunk_text=str(chunk["chunk_text"]),
                    embedding_json=list(chunk["embedding"]),
                    embedding_model=str(chunk["embedding_model"]),
                    content_hash=content_hash,
                    metadata_json=metadata if isinstance(metadata, dict) else {},
                    indexed_at=now,
                )
            )
        self.session.flush()

    def site_storage(self, source: str, *, lock: bool = False) -> tuple[int, int]:
        """Count physical rows, not search results. Never use these IDs to widen reads."""
        if lock:
            begin_sqlite_write(self.session)
        owner = select(Site.account_id).where(Site.site_id == source)
        account = self.session.scalar(owner.with_for_update() if lock else owner)
        ids = [source]
        if account:
            ids.extend(self.session.scalars(select(Site.site_id).where(
                Site.account_id == account,
                (Site.metadata_json["article_source_site"].as_string() == source)
                | (Site.metadata_json["media_source_site"].as_string() == source),
            )))
        docs = select(func.count()).where(SiteKnowledgeDocument.site_id.in_(ids))
        chunks = select(func.count()).where(SiteKnowledgeChunk.site_id.in_(ids))
        statement = select(docs.scalar_subquery(), chunks.scalar_subquery())
        return self.session.execute(statement).one()._tuple()

    def count_documents(self, site_id: str, *, text_site: str = "") -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(SiteKnowledgeDocument)
                .where(
                    _coverage_scope(SiteKnowledgeDocument, site_id, text_site),
                    SiteKnowledgeDocument.post_status != SITE_KNOWLEDGE_STALE_POST_STATUS,
                )
            )
            or 0
        )

    def count_documents_for_account(
        self,
        account_id: str,
        *,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> int:
        normalized_account_id = str(account_id or '').strip()
        if not normalized_account_id:
            return 0
        statement = (
            select(func.count())
            .select_from(SiteKnowledgeDocument)
            .join(Site, Site.site_id == SiteKnowledgeDocument.site_id)
            .where(
                Site.account_id == normalized_account_id,
                SiteKnowledgeDocument.post_status != SITE_KNOWLEDGE_STALE_POST_STATUS,
            )
        )
        if source_type is not None:
            statement = statement.where(SiteKnowledgeDocument.source_type == source_type)
        if exclude_source_type is not None:
            statement = statement.where(
                SiteKnowledgeDocument.source_type != exclude_source_type
            )
        return int(self.session.scalar(statement) or 0)

    def lock_account_and_count_documents(
        self,
        account_id: str,
        *,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> int:
        normalized_account_id = str(account_id or '').strip()
        if not normalized_account_id:
            return 0
        self.session.scalar(
            select(Account.account_id)
            .where(Account.account_id == normalized_account_id)
            .with_for_update()
        )
        return self.count_documents_for_account(
            normalized_account_id,
            source_type=source_type,
            exclude_source_type=exclude_source_type,
        )

    def list_document_counts_by_site(
        self,
        site_ids: list[str],
        *,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[dict[str, object]]:
        normalized_site_ids = list(
            dict.fromkeys(
                str(site_id).strip() for site_id in site_ids if str(site_id).strip()
            )
        )
        if not normalized_site_ids:
            return []
        join_condition = SiteKnowledgeDocument.site_id == Site.site_id
        if source_type is not None:
            join_condition &= SiteKnowledgeDocument.source_type == source_type
        if exclude_source_type is not None:
            join_condition &= SiteKnowledgeDocument.source_type != exclude_source_type
        statement = (
            select(
                Site.site_id,
                Site.name,
                Site.status,
                func.count(SiteKnowledgeDocument.id),
                func.max(SiteKnowledgeDocument.last_indexed_at),
            )
            .select_from(Site)
            .outerjoin(SiteKnowledgeDocument, join_condition)
            .where(Site.site_id.in_(normalized_site_ids))
            .group_by(Site.site_id, Site.name, Site.status)
            .order_by(Site.name.asc(), Site.site_id.asc())
        )
        return [
            {
                "site_id": str(site_id),
                "site_name": str(name or site_id),
                "status": str(status or ""),
                "indexed_document_count": int(document_count or 0),
                "last_indexed_at": last_indexed_at.isoformat() if last_indexed_at else "",
            }
            for site_id, name, status, document_count, last_indexed_at
            in self.session.execute(statement).all()
        ]

    def count_chunks(self, site_id: str, *, text_site: str = "") -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(SiteKnowledgeChunk)
                .where(
                    _coverage_scope(SiteKnowledgeChunk, site_id, text_site),
                    SiteKnowledgeChunk.post_status != SITE_KNOWLEDGE_STALE_POST_STATUS,
                )
            )
            or 0
        )

    def indexed_post_ids(self, site_id: str, post_ids: list[int]) -> list[int]:
        normalized_ids = list(dict.fromkeys(post_id for post_id in post_ids if post_id > 0))
        if not normalized_ids:
            return []
        statement = (
            select(SiteKnowledgeDocument.post_id)
            .where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.post_id.in_(normalized_ids),
                SiteKnowledgeDocument.source_type.in_(("post", "page")),
                SiteKnowledgeDocument.post_status == "publish",
            )
            .distinct()
            .order_by(SiteKnowledgeDocument.post_id.asc())
        )
        return [
            int(post_id)
            for post_id in self.session.scalars(statement)
            if int(post_id or 0) > 0
        ]

    def list_embedding_models(
        self,
        site_id: str,
        *,
        source_types: list[str] | None = None,
        source_id: int | None = None,
        embedding_input: str | None = None,
    ) -> list[str]:
        statement = select(SiteKnowledgeChunk.embedding_model).where(
            SiteKnowledgeChunk.site_id == site_id
        )
        if source_types:
            statement = statement.where(SiteKnowledgeChunk.source_type.in_(source_types))
        if source_id is not None:
            statement = statement.where(SiteKnowledgeChunk.source_id == source_id)
        if embedding_input is not None:
            statement = statement.where(
                SiteKnowledgeChunk.metadata_json["embedding_input"].as_string() == embedding_input
            )
        return [
            str(model)
            for model in self.session.scalars(
                statement.distinct().order_by(SiteKnowledgeChunk.embedding_model.asc())
            )
            if str(model or "").strip()
        ]

    def document_occupancy(
        self, *, site_id: str, source_type: str, source_id: int,
    ) -> tuple[bool, bool]:
        """Physical row and active contract slot. Neither grants read or reuse permission."""
        status = self.session.scalar(
            select(SiteKnowledgeDocument.post_status).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.source_type == source_type,
                SiteKnowledgeDocument.source_id == source_id,
            )
        )
        return status is not None, status not in (None, SITE_KNOWLEDGE_STALE_POST_STATUS)

    def document_exists(self, *, site_id: str, source_type: str, source_id: int) -> bool:
        return self.document_occupancy(
            site_id=site_id, source_type=source_type, source_id=source_id,
        )[0]

    def article_segments(
        self, site_id: str, post_id: int, model: str, limit: int, *, source_type: str = "post",
    ) -> dict[tuple[int, str], list[float]]:
        """Only the previous published revision of this post in this index."""
        if source_type not in ("post", "page"):
            return {}
        c, d = SiteKnowledgeChunk, SiteKnowledgeDocument
        rows = self.session.execute(
            select(c.chunk_index, c.chunk_text, c.embedding_json)
            .join(d, (d.site_id == c.site_id) & (d.source_type == c.source_type)
                  & (d.source_id == c.source_id) & (d.content_hash == c.content_hash))
            .where(
                c.site_id == site_id, c.source_type == source_type, c.source_id == post_id,
                c.post_id == post_id, c.post_type == source_type, c.post_status == "publish",
                d.post_id == post_id, d.post_type == source_type, d.post_status == "publish",
                c.embedding_model == model, c.chunk_index >= 0, c.chunk_index < limit,
            )
        )
        return {(position, text): vector for position, text, vector in rows}

    def document_content_hash(
        self,
        *,
        site_id: str,
        source_type: str,
        source_id: int,
    ) -> str:
        value = self.session.scalar(
            select(SiteKnowledgeDocument.content_hash).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.source_type == source_type,
                SiteKnowledgeDocument.source_id == source_id,
            )
        )
        return str(value or "")

    def media_evidence_documents(
        self,
        *,
        site_id: str,
        attachment_ids: list[int],
    ) -> list[SiteKnowledgeDocument]:
        normalized_ids = list(
            dict.fromkeys(attachment_id for attachment_id in attachment_ids if attachment_id > 0)
        )
        if not normalized_ids:
            return []
        return list(
            self.session.scalars(
                select(SiteKnowledgeDocument)
                .where(
                    SiteKnowledgeDocument.site_id == site_id,
                    SiteKnowledgeDocument.source_type == "media",
                    SiteKnowledgeDocument.source_id.in_(normalized_ids),
                    SiteKnowledgeDocument.post_status == "publish",
                )
                .order_by(SiteKnowledgeDocument.source_id.asc())
            )
        )

    def count_chunks_for_source(
        self, *, site_id: str, source_type: str, source_id: int, include_stale: bool = False,
    ) -> int:
        statement = select(func.count()).select_from(SiteKnowledgeChunk).where(
            SiteKnowledgeChunk.site_id == site_id,
            SiteKnowledgeChunk.source_type == source_type,
            SiteKnowledgeChunk.source_id == source_id,
        )
        if not include_stale:
            statement = statement.where(
                SiteKnowledgeChunk.post_status != SITE_KNOWLEDGE_STALE_POST_STATUS
            )
        return int(self.session.scalar(statement) or 0)

    def count_truncated_documents(self, site_id: str, *, text_site: str = "") -> int:
        documents: Iterable[Any] = self.session.scalars(
            select(SiteKnowledgeDocument.metadata_json).where(
                _coverage_scope(SiteKnowledgeDocument, site_id, text_site)
            )
        )
        return sum(
            1
            for metadata in documents
            if isinstance(metadata, dict) and metadata.get("truncated") is True
        )

    def reference_metadata_for_post_ids(
        self,
        *,
        site_id: str,
        post_ids: list[int],
    ) -> dict[int, dict[str, Any]]:
        normalized_ids = list(dict.fromkeys(post_id for post_id in post_ids if post_id > 0))
        if not normalized_ids:
            return {}
        rows = self.session.execute(
            select(
                SiteKnowledgeDocument.post_id,
                SiteKnowledgeDocument.title,
                SiteKnowledgeDocument.metadata_json,
                SiteKnowledgeDocument.url,
                SiteKnowledgeDocument.content_hash,
                SiteKnowledgeDocument.modified_gmt,
                SiteKnowledgeDocument.source_type,
            ).where(
                SiteKnowledgeDocument.site_id == site_id,
                SiteKnowledgeDocument.post_id.in_(normalized_ids),
                SiteKnowledgeDocument.post_status == "publish",
                SiteKnowledgeDocument.source_type.in_(("post", "page")),
            )
        ).all()
        metadata_by_post_id = {
            int(row[0]): {
                "title": str(row[1] or ""),
                **(row[2] if isinstance(row[2], dict) else {}),
                "url": str(row[3] or ""),
                "content_hash": str(row[4] or ""),
                "modified_gmt": str(row[5] or ""),
                "source_type": str(row[6] or ""),
            }
            for row in rows
        }
        return {
            post_id: metadata_by_post_id[post_id]
            for post_id in normalized_ids
            if post_id in metadata_by_post_id
        }

    def grounding_metadata_for_post_ids(
        self, *, site_id: str, post_ids: list[int],
    ) -> dict[int, dict[str, Any]]:
        ids = {value for value in post_ids if type(value) is int and value > 0}
        if not ids:
            return {}
        # Read citation fields and text in one snapshot, never from metadata
        # supplied chunks or ORM instances cached during candidate search.
        doc, chunk = SiteKnowledgeDocument, SiteKnowledgeChunk
        rows = self.session.execute(
            select(
                doc.post_id, doc.source_type, doc.content_hash, doc.title, doc.url,
                doc.modified_gmt, doc.metadata_json, chunk.chunk_index, chunk.chunk_text,
            )
            .join_from(
                chunk, doc,
                (doc.site_id == chunk.site_id)
                & (doc.source_type == chunk.source_type)
                & (doc.source_id == chunk.source_id)
                & (doc.content_hash == chunk.content_hash),
            )
            .where(
                chunk.site_id == site_id,
                chunk.post_id.in_(ids),
                chunk.source_type.in_(("post", "page")),
                chunk.source_id == chunk.post_id,
                doc.source_id == doc.post_id,
                chunk.post_type == chunk.source_type,
                doc.post_type == doc.source_type,
                chunk.post_status == "publish",
                doc.post_status == "publish",
            )
        )
        metadata: dict[int, dict[str, Any]] = {}
        for row in rows:
            if row.post_id not in metadata:
                extra = row.metadata_json if isinstance(row.metadata_json, dict) else {}
                metadata[row.post_id] = {
                    "source_type": row.source_type, "content_hash": row.content_hash,
                    "title": row.title, "url": row.url, "modified_gmt": row.modified_gmt,
                    "delivery_evidence": extra.get("delivery_evidence"),
                    "truncated": extra.get("truncated"), "chunks": {},
                }
            source = metadata[row.post_id]
            if source["source_type"] == row.source_type:
                source["chunks"][row.chunk_index] = row.chunk_text
        return metadata

    def last_sync_at(self, site_id: str, *, text_site: str = "") -> datetime | None:
        return self.session.scalar(
            select(func.max(SiteKnowledgeDocument.last_indexed_at)).where(
                _coverage_scope(SiteKnowledgeDocument, site_id, text_site)
            )
        )

    def post_type_counts(self, site_id: str, *, text_site: str = "") -> dict[str, int]:
        rows = self.session.execute(
            select(SiteKnowledgeDocument.post_type, func.count())
            .where(_coverage_scope(SiteKnowledgeDocument, site_id, text_site))
            .group_by(SiteKnowledgeDocument.post_type)
        ).all()
        return {str(post_type): int(count or 0) for post_type, count in rows}

    def source_type_counts(self, site_id: str, *, text_site: str = "") -> dict[str, int]:
        rows = self.session.execute(
            select(SiteKnowledgeDocument.source_type, func.count())
            .where(_coverage_scope(SiteKnowledgeDocument, site_id, text_site))
            .group_by(SiteKnowledgeDocument.source_type)
        ).all()
        return {str(source_type): int(count or 0) for source_type, count in rows}

    def coverage_evidence(self, site_id: str, *, text_site: str = "") -> dict[str, Any]:
        """Return indexed counts and only evidence-backed staleness signals.

        Whole-site denominators belong to the WordPress connector.  The Cloud
        index cannot infer them from its own rows, so this method deliberately
        reports counts plus comparable stale rows rather than manufacturing a
        percentage from the indexed set.
        """
        documents = list(
            self.session.scalars(
                select(SiteKnowledgeDocument).where(
                    _coverage_scope(SiteKnowledgeDocument, site_id, text_site)
                )
            )
        )
        stale_count = 0
        comparable_count = 0
        for document in documents:
            modified = _parse_source_datetime(document.modified_gmt)
            indexed = _as_utc(document.last_indexed_at)
            if modified is None or indexed is None:
                continue
            comparable_count += 1
            if modified > indexed:
                stale_count += 1
        return {
            "indexed_documents": len(documents),
            "post_type_counts": self.post_type_counts(site_id, text_site=text_site),
            "source_type_counts": self.source_type_counts(site_id, text_site=text_site),
            "stale_document_count": stale_count,
            "staleness_comparable_document_count": comparable_count,
        }

    def has_running_sync(self, site_id: str) -> bool:
        count = self.session.scalar(
            select(func.count())
            .select_from(RunRecord)
            .where(
                RunRecord.site_id == site_id,
                RunRecord.ability_name == "npcink-cloud/site-knowledge-sync",
                RunRecord.status.in_(("queued", "running")),
            )
        )
        return int(count or 0) > 0

    def latest_active_sync(self, site_id: str) -> RunRecord | None:
        return self.session.scalar(
            select(RunRecord)
            .where(
                RunRecord.site_id == site_id,
                RunRecord.ability_name == "npcink-cloud/site-knowledge-sync",
                RunRecord.status.in_(("queued", "running")),
            )
            .order_by(
                RunRecord.processing_started_at.desc(),
                RunRecord.started_at.desc(),
                RunRecord.run_id.desc(),
            )
            .limit(1)
        )

    def latest_failed_sync(self, site_id: str) -> RunRecord | None:
        return self.session.scalar(
            select(RunRecord)
            .where(
                RunRecord.site_id == site_id,
                RunRecord.ability_name == "npcink-cloud/site-knowledge-sync",
                RunRecord.status == "failed",
            )
            .order_by(RunRecord.finished_at.desc(), RunRecord.started_at.desc())
            .limit(1)
        )

    def list_search_chunks(
        self,
        *,
        site_id: str,
        post_types: list[str],
        statuses: list[str],
        source_types: list[str],
        current_post_id: int,
        limit: int,
        omit_vectors: bool = False,
    ) -> list[SiteKnowledgeChunk]:
        statement = select(SiteKnowledgeChunk).where(SiteKnowledgeChunk.site_id == site_id)
        if omit_vectors:
            statement = statement.options(defer(SiteKnowledgeChunk.embedding_json, raiseload=True))
        if post_types:
            statement = statement.where(SiteKnowledgeChunk.post_type.in_(post_types))
        if statuses:
            statement = statement.where(SiteKnowledgeChunk.post_status.in_(statuses))
        if source_types:
            statement = statement.where(SiteKnowledgeChunk.source_type.in_(source_types))
        if current_post_id > 0:
            statement = statement.where(SiteKnowledgeChunk.post_id != current_post_id)
        return list(
            self.session.scalars(
                statement.order_by(SiteKnowledgeChunk.indexed_at.desc()).limit(max(1, limit))
            )
        )


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_source_datetime(value: str | None) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_utc(parsed)
