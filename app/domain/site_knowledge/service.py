from __future__ import annotations

import hashlib
import html
import json
import logging
import math
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.adapters.providers.base import (
    ProviderAdapter,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.registry import execution_connections_by_provider
from app.adapters.providers.route_identity import ProviderRoute, provider_connection_route
from app.core.config import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EMBEDDING_PROVIDER,
    Settings,
    get_settings,
)
from app.core.db import begin_sqlite_write
from app.core.error_taxonomy import PROVIDER_BUDGET_DISPATCH_REPLAYED
from app.core.models import ProviderConnection, Site
from app.domain.agent_workflow_metadata import (
    SITE_KNOWLEDGE_SUGGESTION_AGENT_ID,
    get_agent_handoff_metadata,
)
from app.domain.provider_connections.runtime_settings import is_local_preview_embedding_connection
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.site_knowledge import article_projection, native_media
from app.domain.site_knowledge.anchor_context import source_prose_for_anchor
from app.domain.site_knowledge.article_embedding import (
    ANSWER_QUERY,
    ARTICLE_SPACE,
    ArticleEmbeddingGrant,
    _configured_reader,
    account_revision,
    has_article_partition,
    rejects_parallel_write,
)
from app.domain.site_knowledge.backends import (
    SiteKnowledgeBackendError,
    SiteKnowledgeVectorBackend,
    VectorSearchHit,
    build_vector_backend,
)
from app.domain.site_knowledge.contracts import (
    ALLOWED_RESULT_GRANULARITIES,
    ALLOWED_SEARCH_INTENTS,
    MAX_SITE_KNOWLEDGE_STATUS_POST_IDS,
    NATIVE_ARTICLES_SURFACE,
    PUBLIC_POST_STATUSES,
    PUBLIC_POST_TYPES,
    PUBLIC_SOURCE_TYPES,
    SITE_KNOWLEDGE_CONTRACTS,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_STATUS_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
    SiteKnowledgeContractViolation,
    coerce_positive_int,
    is_reference_query,
    normalize_media_source_page,
    normalize_source_items,
    normalize_source_passages,
    reject_comment_search,
    valid_article_change,
    valid_projected_text,
    validate_delivery_sources,
    validate_site_knowledge_runtime_contract,
)
from app.domain.site_knowledge.delivery_evidence import PUBLIC_TEXT_V3, normalize_delivery_evidence
from app.domain.site_knowledge.delivery_settings import site_delivery_state
from app.domain.site_knowledge.embedding import (
    cosine_similarity,
    embed_text_deterministic,
)
from app.domain.site_knowledge.internal_link_search_quality import (
    rank_internal_link_search_results,
)
from app.domain.site_knowledge.media_search_quality import (
    collapse_media_search_duplicates,
    rank_media_search_results,
)
from app.domain.site_knowledge.recommendation_quality import (
    apply_recommendation_quality_controls_v2,
)
from app.domain.site_knowledge.related_content_search_quality import (
    rank_related_content_search_results,
)
from app.domain.site_knowledge.repository import SiteKnowledgeRepository
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID,
    SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID,
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
    VL_DIMENSIONS,
    VL_METRIC,
    VL_SPACE_ID,
    embedding_space_id,
    matches_vl_profile,
)

if TYPE_CHECKING:
    from app.core.models import RunRecord
    from app.domain.runtime.provider_execution import (
        ProviderBudgetGuard,
        RuntimeProviderExecutionService,
    )
from app.domain.site_knowledge.rerankers import (
    MAX_SEARCH_QUERY_CHARS,
    SiliconFlowSiteKnowledgeReranker,
    SiteKnowledgeRerankError,
    build_site_knowledge_reranker,
    mask_article_text,
)

logger = logging.getLogger(__name__)

MAX_CHUNK_CHARS = 900
CHUNK_OVERLAP_CHARS = 120
MAX_DOCUMENT_CONTENT_CHARS = 50000
MAX_CHUNKS_PER_DOCUMENT = 64
MAX_SEARCH_FILTER_ITEMS = 20
MAX_SYNC_POST_IDS = 1000
MAX_EXPLICIT_SQL_SEARCH_CHUNKS = 5000
DEFAULT_EVIDENCE_MIN_SCORE = 0.45
DEFAULT_REQUIRED_EVIDENCE_SOURCES = 1
ALLOWED_NO_HIT_POLICIES = frozenset({"abstain", "fallback_to_general", "return_empty"})
GENERIC_INTERNAL_LINK_ANCHORS = frozenset(
    {
        "主题",
        "文章",
        "内容",
        "这里",
        "本文",
        "本页",
        "文章内容",
        "相关内容",
        "更多内容",
        "相关主题",
        "topic",
        "article",
        "content",
        "here",
        "this",
        "post",
        "page",
        "link",
        "readmore",
        "wordpress",
        "cloud",
    }
)
ProgressCallback = Callable[[dict[str, Any]], None]
EmbeddingUsageCallback = Callable[
    [str, ProviderExecutionRequest, ProviderExecutionResult | None, ProviderExecutionError | None],
    None,
]

STYLE_SCRIPT_BLOCK_PATTERN = re.compile(
    r"<(?:style|script)\b[^>]*>.*?</(?:style|script)\b[^>]*>",
    flags=re.IGNORECASE | re.DOTALL,
)
HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
CSS_RULE_PATTERN = re.compile(
    r"(?:@[a-z][a-z0-9_-]*\s+[^{]{0,160}|[.#]?[a-z_][a-z0-9_-]*)\s*\{[^{}]{0,1200}\}",
    flags=re.IGNORECASE,
)


class SiteKnowledgeService:
    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        providers: dict[str, ProviderAdapter] | None = None,
        progress_callback: ProgressCallback | None = None,
        embedding_usage_callback: EmbeddingUsageCallback | None = None,
        account_id: str = '',
        account_vector_document_limit: int | None = None,
        account_media_image_limit: int | None = None,
        budget_guard: ProviderBudgetGuard | None = None,
        budget_run: RunRecord | None = None,
        article_index: str = "",
        remote_execution: RuntimeProviderExecutionService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.providers = providers or {}
        self.progress_callback = progress_callback
        self.embedding_usage_callback = embedding_usage_callback
        self.account_id = str(account_id or '').strip()
        self.account_vector_document_limit = account_vector_document_limit
        self.account_media_image_limit = account_media_image_limit
        self.budget_guard = budget_guard
        self.budget_run = budget_run
        self.article_index = article_index
        self.remote_execution = remote_execution
        self.repository = SiteKnowledgeRepository(session)
        self.reranker = build_site_knowledge_reranker(self.settings)
        self.embedding_provider_id = str(
            self.settings.site_knowledge_embedding_provider or DEFAULT_EMBEDDING_PROVIDER
        )
        self.embedding_model = str(
            self.settings.site_knowledge_embedding_model or DEFAULT_EMBEDDING_MODEL
        )
        self.embedding_space_id = embedding_space_id(
            provider_id=self.embedding_provider_id,
            model_id=self.embedding_model,
        )
        self.embedding_dimensions = int(self.settings.site_knowledge_embedding_dimensions)
        self.local_multimodal_embedding = (
            self.embedding_provider_id == SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID
            and self.embedding_model == SITE_KNOWLEDGE_LOCAL_PREVIEW_MODEL_ID
        )
        self._reset_embedding_attempts("")

    @cached_property
    def vector_backend(self) -> SiteKnowledgeVectorBackend | None:
        # A scoped withdrawal must remain SQL-only even after retrieval is disabled.
        if (self.settings.site_knowledge_vector_backend == "zilliz_cloud"
                and self._publication_binding()):
            return None
        return build_vector_backend(self.settings)

    def execute(
        self,
        *,
        site_id: str,
        ability_name: str,
        contract_version: str,
        input_payload: dict[str, Any],
        run_id: str,
    ) -> dict[str, Any]:
        validate_site_knowledge_runtime_contract(
            ability_name=ability_name,
            contract_version=contract_version,
            input_payload=input_payload,
        )
        if ability_name == SITE_KNOWLEDGE_SYNC_ABILITY:
            return self.sync(site_id=site_id, input_payload=input_payload, run_id=run_id)
        if ability_name == SITE_KNOWLEDGE_STATUS_ABILITY:
            return self.status(site_id=site_id, input_payload=input_payload)
        if ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY:
            return self.search(site_id=site_id, input_payload=input_payload, run_id=run_id)
        raise SiteKnowledgeContractViolation(
            "site_knowledge.unknown_ability",
            "site knowledge ability_name is not supported",
        )

    def sync(
        self,
        *,
        site_id: str,
        input_payload: dict[str, Any],
        run_id: str,
    ) -> dict[str, Any]:
        validate_delivery_sources(input_payload)
        self._reset_embedding_attempts(run_id)
        sync_mode = str(input_payload.get("sync_mode") or "refresh").strip().lower()
        source_items = normalize_source_items(
            input_payload, ability_name=SITE_KNOWLEDGE_SYNC_ABILITY
        )
        pending: list[dict[str, Any]] | None = None
        if rejects_parallel_write(self.repository.session, site_id, input_payload):
            raise SiteKnowledgeBackendError("site_knowledge.scope_invalid", "Use scoped changes")
        article_change = bool(self.article_index and site_id == self.article_index)
        if (self.article_index or "index_surface" in input_payload) and not (
            article_change and valid_article_change(input_payload)
        ):
            raise SiteKnowledgeBackendError("site_knowledge.scope_invalid", "Unbound change")
        if (
            sync_mode != "delete"
            and not (article_change and input_payload.get("withdrawn_post_ids"))
            and self.embedding_provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        ):
            self._require_sql_authority()
            self._require_embedding_pricing()
            if (
                sync_mode != "refresh" or input_payload.get("maintenance") is not None
                or any(input_payload.get(key) for key in (
                    "media_items", "withdrawn_post_ids", "withdrawn_comment_ids",
                ))
            ):
                raise SiteKnowledgeBackendError(
                    "site_knowledge.unsupported_refresh", "remote text refresh only"
                )
            pending = []
        if source_items is not None:
            # Preflight the entire selection before any SQL/vector deletion.
            for source_type, source_id in source_items:
                if source_type in ("post", "page") and (
                    ("page" if source_type == "post" else "post", source_id) in source_items
                    or self.repository.has_other_post_root(
                        site_id=site_id, source_type=source_type, source_id=source_id
                    )
                    or (
                        self.vector_backend is not None
                        and self.vector_backend.has_source_index(
                            site_id, "page" if source_type == "post" else "post", source_id
                        )
                    )
                ):
                    raise SiteKnowledgeContractViolation(
                        "site_knowledge.source_identity_conflict",
                        "post/page identity conflicts with another stored or selected root",
                    )
        if input_payload.get("maintenance") is not None:
            raise SiteKnowledgeContractViolation(
                "site_knowledge.maintenance_not_active", "No full sync has been requested"
            )
        post_ids = _coerce_post_ids(input_payload.get("post_ids"))
        documents = input_payload.get("documents")
        documents = documents if isinstance(documents, list) else []
        media_items = input_payload.get("media_items")
        media_items = media_items if isinstance(media_items, list) else []
        withdrawn_post_ids = _refresh_withdrawal_ids(input_payload, "withdrawn_post_ids", sync_mode)
        withdrawn_comment_ids = _refresh_withdrawal_ids(
            input_payload, "withdrawn_comment_ids", sync_mode
        )
        delivered_post_ids = {
            _coerce_int(item.get("post_id"), default=0)
            for item in documents
            if isinstance(item, dict)
        }
        if set(withdrawn_post_ids) & delivered_post_ids:
            raise SiteKnowledgeContractViolation(
                "site_knowledge.conflicting_withdrawal",
                "a source cannot be delivered and withdrawn in the same refresh",
            )
        incremental_media_refresh = _is_complete_media_refresh(
            sync_mode=sync_mode,
            post_ids=post_ids,
            documents=documents,
            comments=[],
            media_items=media_items,
        )
        total_documents = len(documents) + len(media_items)

        deleted_entries = 0
        self._emit_sync_progress(
            status="running",
            stage="preparing",
            message="Preparing public site content for indexing.",
            sync_mode=sync_mode,
            total_documents=total_documents,
        )
        if source_items is not None:
            self._emit_sync_progress(
                status="running",
                stage="cleaning",
                message="Removing existing Cloud index entries.",
                sync_mode=sync_mode,
                total_documents=total_documents,
            )
            for source_type, source_id in source_items:
                related = (
                    self.repository.associated_comment_ids(
                        site_id=site_id, parent_post_id=source_id
                    ) if source_type in ("post", "page") else []
                )
                identities = [(source_type, source_id)]
                identities.extend(("comment", item) for item in related)
                for identity_type, identity_id in identities:
                    if self.vector_backend is not None:
                        self.vector_backend.delete_source_index(
                            site_id, identity_type, identity_id
                        )
                    deleted_entries += self.repository.delete_source_index(
                        site_id=site_id, source_type=identity_type, source_id=identity_id
                    )
                if self.vector_backend is not None and source_type in ("post", "page"):
                    # Exact parent/type filter also reaches vector-only comments.
                    self.vector_backend.delete_associated_comment_indexes(site_id, source_id)
            self._emit_sync_progress(
                status="completed",
                stage="completed",
                message="Index cleanup completed.",
                sync_mode=sync_mode,
                total_documents=total_documents,
                deleted_entries=deleted_entries,
                percent=100,
            )
            return self._sync_response(
                status="completed",
                run_id=run_id,
                sync_mode=sync_mode,
                accepted_documents=0,
                indexed_documents=0,
                indexed_chunks=0,
                failed_documents=0,
                deleted_entries=deleted_entries,
                progress=self._sync_progress(
                    status="completed",
                    stage="completed",
                    message="Index cleanup completed.",
                    sync_mode=sync_mode,
                    total_documents=total_documents,
                    deleted_entries=deleted_entries,
                    percent=100,
                ),
            )

        # These IDs are explicit signed source-withdrawal evidence, never inferred
        # from an empty/partial collection. They use the existing deletion scope.
        if withdrawn_post_ids:
            if self.vector_backend is not None:
                self.vector_backend.delete_post_indexes(site_id, withdrawn_post_ids)
            deleted_entries += self.repository.delete_post_indexes(site_id, withdrawn_post_ids)
        for comment_id in withdrawn_comment_ids:
            if self.vector_backend is not None:
                self.vector_backend.delete_source_index(site_id, "comment", comment_id)
            deleted_entries += self.repository.delete_source_index(
                site_id=site_id, source_type="comment", source_id=comment_id
            )

        accepted_documents = 0
        indexed_documents = 0
        indexed_chunks = 0
        failed_documents = 0
        truncated_documents = 0
        skipped_documents = 0
        skipped_due_to_quota = 0
        unchanged_documents = 0
        processed_documents = 0
        source_site = self.budget_run.site_id if article_change and self.budget_run else site_id
        site_document_count, site_chunk_count = self.repository.site_storage(source_site)
        account_document_count = (
            self.repository.count_documents_for_account(
                self.account_id,
                exclude_source_type="media",
            )
            if self.account_id and self.account_vector_document_limit is not None
            else None
        )
        account_document_limit = int(self.account_vector_document_limit or 0)
        account_media_image_count = (
            self.repository.count_documents_for_account(
                self.account_id,
                source_type="media",
            )
            if self.account_id and self.account_media_image_limit is not None
            else None
        )
        account_media_image_limit = int(self.account_media_image_limit or 0)
        remaining_run_documents = int(self.settings.site_knowledge_max_sync_documents_per_run)
        remaining_run_chunks = int(self.settings.site_knowledge_max_sync_chunks_per_run)
        if pending is not None:
            # Bound in-memory staging and reject oversized refreshes instead of publishing a prefix.
            remaining_run_chunks = min(remaining_run_chunks, MAX_CHUNKS_PER_DOCUMENT)
        quota_limited = False
        starting_chunks = site_chunk_count
        staged_sources: set[tuple[str, int]] = set()

        for raw_document in [*documents, *media_items]:
            document = raw_document if isinstance(raw_document, dict) else {}
            self._emit_sync_progress(
                status="running",
                stage="embedding",
                message="Chunking content and creating embeddings.",
                sync_mode=sync_mode,
                processed_documents=processed_documents,
                total_documents=total_documents,
                accepted_documents=accepted_documents,
                indexed_documents=indexed_documents,
                indexed_chunks=indexed_chunks,
                failed_documents=failed_documents,
                skipped_documents=skipped_documents,
                skipped_due_to_quota=skipped_due_to_quota,
                deleted_entries=deleted_entries,
            )
            if article_change:
                normalized = _normalize_public_document(document)
            else:
                normalized = _normalize_public_media(document)
            if normalized is None:
                failed_documents += 1
                processed_documents += 1
                continue
            source_type = str(normalized["source_type"])
            source_id = _coerce_int(normalized.get("source_id"), default=0)
            existing_document, counted = self.repository.document_occupancy(
                site_id=site_id,
                source_type=source_type,
                source_id=source_id,
            )
            existing_chunks = self.repository.count_chunks_for_source(
                include_stale=True,
                site_id=site_id,
                source_type=source_type,
                source_id=source_id,
            )
            if (
                pending is None
                and ((incremental_media_refresh and source_type == "media")
                 or (article_change and source_type == "post"))
                and counted
                and self.repository.document_content_hash(
                    site_id=site_id,
                    source_type=source_type,
                    source_id=source_id,
                )
                == str(normalized["content_hash"])
                and self.repository.list_embedding_models(
                    site_id, source_types=[source_type], source_id=source_id,
                    embedding_input="image_pixels.v1" if self.local_multimodal_embedding else None,
                ) == [self.embedding_space_id]
            ):
                accepted_documents += 1
                unchanged_documents += 1
                processed_documents += 1
                continue
            if pending is not None:
                # A replacement can credit its prior chunks only once per atomic batch.
                if (source_type, source_id) in staged_sources:
                    raise SiteKnowledgeBackendError(
                        "site_knowledge.refresh_incomplete", "duplicate source in remote refresh"
                    )
                # Publication removes the opposite WordPress type for this ID under
                # lock. Credit its occupancy, never its content or embedding.
                if article_change and source_type in ("post", "page"):
                    other = "page" if source_type == "post" else "post"
                    occupied, active = self.repository.document_occupancy(
                        site_id=site_id, source_type=other, source_id=source_id,
                    )
                    if occupied:
                        existing_document = True
                        counted = counted or active
                        existing_chunks += self.repository.count_chunks_for_source(
                            site_id=site_id, source_type=other, source_id=source_id,
                            include_stale=True,
                        )
                staged_sources.add((source_type, source_id))
            if remaining_run_documents <= 0:
                skipped_documents += 1
                skipped_due_to_quota += 1
                quota_limited = True
                processed_documents += 1
                continue
            if not existing_document and site_document_count >= int(
                self.settings.site_knowledge_max_indexed_documents_per_site
            ):
                if pending is not None:
                    raise SiteKnowledgeBackendError(
                        "site_knowledge.capacity_exhausted", "Site document capacity reached"
                    )
                skipped_documents += 1
                skipped_due_to_quota += 1
                quota_limited = True
                processed_documents += 1
                continue
            if (
                not counted
                and source_type != "media"
                and account_document_count is not None
                and account_document_limit > 0
            ):
                if pending is None:
                    account_document_count = self.repository.lock_account_and_count_documents(
                        self.account_id, exclude_source_type="media",
                    )
                if account_document_count >= account_document_limit:
                    if pending is not None:
                        raise SiteKnowledgeBackendError(
                            "site_knowledge.capacity_exhausted", "Account document capacity reached"
                        )
                    skipped_documents += 1
                    skipped_due_to_quota += 1
                    quota_limited = True
                    processed_documents += 1
                    continue
            if (
                not counted
                and source_type == "media"
                and account_media_image_count is not None
                and account_media_image_limit > 0
            ):
                account_media_image_count = self.repository.lock_account_and_count_documents(
                    self.account_id,
                    source_type="media",
                )
                if account_media_image_count >= account_media_image_limit:
                    skipped_documents += 1
                    skipped_due_to_quota += 1
                    quota_limited = True
                    processed_documents += 1
                    continue
            available_site_chunks = int(
                self.settings.site_knowledge_max_indexed_chunks_per_site
            ) - max(0, site_chunk_count - existing_chunks)
            allowed_chunks = min(MAX_CHUNKS_PER_DOCUMENT, remaining_run_chunks)
            # Remote refresh checks the net size after staging all replacements.
            if pending is None:
                allowed_chunks = min(allowed_chunks, max(existing_chunks, available_site_chunks))
            if allowed_chunks <= 0:
                skipped_documents += 1
                skipped_due_to_quota += 1
                quota_limited = True
                processed_documents += 1
                continue
            accepted_documents += 1
            chunks = self._build_chunks(
                normalized,
                site_id=self.budget_run.site_id if article_change and self.budget_run else site_id,
                run_id=run_id,
                ability_name=SITE_KNOWLEDGE_SYNC_ABILITY,
                max_chunks=allowed_chunks,
                defer_embedding=pending is not None,
            )
            if not chunks:
                failed_documents += 1
                processed_documents += 1
                continue
            if allowed_chunks < MAX_CHUNKS_PER_DOCUMENT and _chunks_include_limit_truncation(
                chunks
            ):
                quota_limited = True
                if existing_document:
                    # Never replace a complete source with a prefix just to fit the quota.
                    accepted_documents -= 1
                    skipped_documents += 1
                    skipped_due_to_quota += 1
                    processed_documents += 1
                    continue
            document_truncated = (
                bool(normalized.get("content_truncated"))
                or bool(normalized.get("delivery_truncated"))
                or _chunks_include_limit_truncation(chunks)
            )
            if document_truncated:
                truncated_documents += 1
            self._emit_sync_progress(
                status="running",
                stage="writing",
                message="Writing chunks to the Cloud index.",
                sync_mode=sync_mode,
                processed_documents=processed_documents,
                total_documents=total_documents,
                accepted_documents=accepted_documents,
                indexed_documents=indexed_documents,
                indexed_chunks=indexed_chunks,
                failed_documents=failed_documents,
                skipped_documents=skipped_documents,
                skipped_due_to_quota=skipped_due_to_quota,
                deleted_entries=deleted_entries,
            )
            if pending is None and not counted and source_type != "media" and (
                account_document_count is not None and account_document_limit > 0
            ):
                account_document_count = self.repository.lock_account_and_count_documents(
                    self.account_id,
                    exclude_source_type="media",
                )
                existing_document, counted = self.repository.document_occupancy(
                    site_id=site_id,
                    source_type=source_type,
                    source_id=source_id,
                )
                if not counted and account_document_count >= account_document_limit:
                    accepted_documents -= 1
                    skipped_documents += 1
                    skipped_due_to_quota += 1
                    quota_limited = True
                    processed_documents += 1
                    continue
            if not counted and source_type == "media" and (
                account_media_image_count is not None and account_media_image_limit > 0
            ):
                account_media_image_count = self.repository.lock_account_and_count_documents(
                    self.account_id,
                    source_type="media",
                )
                existing_document, counted = self.repository.document_occupancy(
                    site_id=site_id,
                    source_type=source_type,
                    source_id=source_id,
                )
                if not counted and account_media_image_count >= account_media_image_limit:
                    accepted_documents -= 1
                    skipped_documents += 1
                    skipped_due_to_quota += 1
                    quota_limited = True
                    processed_documents += 1
                    continue
            if pending is None:
                # A progress callback may have committed since admission. Recheck before
                # either backend is changed, serializing with the isolated media writer.
                live_docs, live_chunks = self.repository.site_storage(source_site, lock=True)
                live_existing = self.repository.document_exists(
                    site_id=site_id, source_type=source_type, source_id=source_id,
                )
                live_size = self.repository.count_chunks_for_source(
                    include_stale=True,
                    site_id=site_id, source_type=source_type, source_id=source_id,
                )
                doc_limit = self.settings.site_knowledge_max_indexed_documents_per_site
                if (not live_existing and live_docs >= doc_limit
                        or live_chunks + len(chunks) - live_size > max(
                            live_chunks, self.settings.site_knowledge_max_indexed_chunks_per_site
                        )):
                    accepted_documents -= 1
                    skipped_documents += 1
                    skipped_due_to_quota += 1
                    quota_limited = True
                    processed_documents += 1
                    continue
            # Preparation and quota checks must finish before replacing this source.
            # SQL upsert replaces its chunks without deleting its document row.
            if self.vector_backend is not None:
                self.vector_backend.upsert_chunks(
                    site_id=site_id,
                    chunks=[
                        {
                            **chunk,
                            "post_id": _coerce_int(normalized.get("post_id"), default=0),
                            "source_type": str(normalized["source_type"]),
                            "source_id": _coerce_int(normalized.get("source_id"), default=0),
                            "parent_post_id": _coerce_int(
                                normalized.get("parent_post_id"), default=0
                            ),
                            "post_type": str(normalized["post_type"]),
                            "post_status": str(normalized["post_status"]),
                            "title": str(normalized["title"]),
                            "url": str(normalized["url"]),
                            "content_hash": str(normalized["content_hash"]),
                        }
                        for chunk in chunks
                    ],
                )
            publication: dict[str, Any] = dict(
                site_id=site_id,
                post_id=_coerce_int(normalized.get("post_id"), default=0),
                source_type=str(normalized["source_type"]),
                source_id=_coerce_int(normalized.get("source_id"), default=0),
                parent_post_id=(
                    _coerce_int(normalized.get("parent_post_id"), default=0)
                    if normalized.get("parent_post_id") is not None
                    else None
                ),
                post_type=str(normalized["post_type"]),
                post_status=str(normalized["post_status"]),
                title=str(normalized["title"]),
                url=str(normalized["url"]),
                modified_gmt=str(normalized["modified_gmt"]),
                content_hash=str(normalized["content_hash"]),
                run_id=run_id,
                metadata={
                    "content_truncated": bool(normalized.get("content_truncated")),
                    "delivery_evidence": normalized.get("delivery_evidence"),
                    "delivery_truncated": normalized.get("delivery_truncated"),
                    "chunk_limit_truncated": _chunks_include_limit_truncation(chunks),
                    "truncated": document_truncated,
                    "source_content_chars": _coerce_int(
                        normalized.get("source_content_chars"), default=0
                    ),
                    "indexed_content_chars": _coerce_int(
                        normalized.get("indexed_content_chars"), default=0
                    ),
                    "max_content_chars": MAX_DOCUMENT_CONTENT_CHARS,
                    "chunk_count": len(chunks),
                    "max_chunks": MAX_CHUNKS_PER_DOCUMENT,
                    "effective_max_chunks": allowed_chunks,
                    "quota_limited": bool(quota_limited),
                    "excerpt": str(normalized.get("excerpt") or "")[:1000],
                    "taxonomies": normalized.get("taxonomies")
                    if isinstance(normalized.get("taxonomies"), dict)
                    else {"category": [], "post_tag": []},
                    "media_fingerprint": str(normalized.get("media_fingerprint") or "")[:128],
                    "visual_evidence": normalized.get("visual_evidence")
                    if isinstance(normalized.get("visual_evidence"), dict)
                    else {},
                },
                chunks=chunks,
            )
            if pending is None:
                self.repository.upsert_document_with_chunks(**publication)
            else:
                pending.append(publication)
            indexed_documents += 1
            indexed_chunks += len(chunks)
            remaining_run_documents -= 1
            remaining_run_chunks = max(0, remaining_run_chunks - len(chunks))
            if not existing_document:
                site_document_count += 1
            if not counted:
                if source_type != "media" and account_document_count is not None:
                    account_document_count += 1
                if source_type == "media" and account_media_image_count is not None:
                    account_media_image_count += 1
            site_chunk_count = max(0, site_chunk_count - existing_chunks) + len(chunks)
            processed_documents += 1
            self._emit_sync_progress(
                status="running",
                stage="embedding",
                message="Indexing is still running.",
                sync_mode=sync_mode,
                processed_documents=processed_documents,
                total_documents=total_documents,
                accepted_documents=accepted_documents,
                indexed_documents=indexed_documents,
                indexed_chunks=indexed_chunks,
                failed_documents=failed_documents,
                skipped_documents=skipped_documents,
                skipped_due_to_quota=skipped_due_to_quota,
                deleted_entries=deleted_entries,
            )

        if pending is not None:
            if site_chunk_count > max(
                starting_chunks, self.settings.site_knowledge_max_indexed_chunks_per_site
            ):
                raise SiteKnowledgeBackendError(
                    "site_knowledge.capacity_exhausted", "Site chunk capacity reached"
                )
            if failed_documents or skipped_documents or quota_limited:
                raise SiteKnowledgeBackendError(
                    "site_knowledge.refresh_incomplete", "incomplete remote refresh"
                )
            if article_change and article_projection.policy_projection(
                self.settings, self._publication_binding()
            ):
                article_projection.prepare_write(
                    self.repository.session,
                    self.settings,
                    source_site,
                    self._publication_binding(),
                    publish=False,
                )
            self._embed_remote_refresh(site_id, source_site, run_id, pending)
            self._publish_remote_refresh(site_id, pending)
        if article_change and self.budget_run is not None:
            article_projection.on_change(
                self.repository.session, self.settings, self.budget_run,
                input_payload["post_ids"][0],
            )

        progress = self._sync_progress(
            status="completed",
            stage="limited" if quota_limited else "completed",
            message=(
                "Indexing completed with quota limits; remaining content will need later batches."
                if quota_limited
                else "Index is ready for search."
            ),
            sync_mode=sync_mode,
            processed_documents=processed_documents,
            total_documents=total_documents,
            accepted_documents=accepted_documents,
            indexed_documents=indexed_documents,
            indexed_chunks=indexed_chunks,
            failed_documents=failed_documents,
            skipped_documents=skipped_documents,
            skipped_due_to_quota=skipped_due_to_quota,
            unchanged_documents=unchanged_documents,
            deleted_entries=deleted_entries,
            percent=100,
        )
        self._emit_sync_progress(**progress)

        stored_docs, stored_chunks = self.repository.site_storage(source_site)
        return self._sync_response(
            status="completed",
            run_id=run_id,
            sync_mode=sync_mode,
            accepted_documents=accepted_documents,
            indexed_documents=indexed_documents,
            indexed_chunks=indexed_chunks,
            failed_documents=failed_documents,
            truncated_documents=truncated_documents,
            skipped_documents=skipped_documents,
            skipped_due_to_quota=skipped_due_to_quota,
            unchanged_documents=unchanged_documents,
            deleted_entries=deleted_entries,
            progress=progress,
            quota=self._quota_snapshot(
                indexed_posts=stored_docs,
                indexed_chunks=stored_chunks,
                skipped_documents=skipped_documents,
                skipped_due_to_quota=skipped_due_to_quota,
            ),
        )

    def text_site(self, site_id: str) -> str:
        """Resolve storage only. Never borrow a native quote, ability or provider."""
        reader = self._text_reader(site_id)
        return reader.read_index if reader else site_id

    def _text_reader(self, site_id: str) -> ArticleEmbeddingGrant | None:
        session = self.repository.session
        try:
            reader = _configured_reader(session, site_id)
        except RuntimeErrorBase as exc:
            raise SiteKnowledgeBackendError(exc.error_code, "Text index unavailable") from exc
        if reader is None:
            if has_article_partition(session, site_id):
                raise SiteKnowledgeBackendError(
                    "site_knowledge.index_not_ready", "Missing article source binding"
                )
            return None
        if (not reader.available_in(self.settings.environment)
                or not reader.owns_index(session, site_id)):
            raise SiteKnowledgeBackendError("site_knowledge.scope_invalid", "Invalid text index")
        return reader

    def status(self, *, site_id: str, input_payload: dict[str, Any]) -> dict[str, Any]:
        media_page = normalize_media_source_page(
            input_payload, ability_name=SITE_KNOWLEDGE_STATUS_ABILITY
        )
        source_items = normalize_source_items(
            input_payload, ability_name=SITE_KNOWLEDGE_STATUS_ABILITY
        )
        include_coverage = bool(input_payload.get("include_coverage"))
        requested_post_ids = _coerce_post_ids(input_payload.get("post_ids"))[
            :MAX_SITE_KNOWLEDGE_STATUS_POST_IDS
        ]
        media_attachment_ids = _coerce_post_ids(input_payload.get("media_attachment_ids"))[:20]
        reader = self._text_reader(site_id)
        media_access = native_media.delivery_status(
            self.repository.session, self.settings, site_id, media_attachment_ids, media_page
        )
        # Managed customers have exactly one media partition and one text partition.
        storage = native_media.media_index_id(site_id) if media_access else site_id
        text_site = reader.read_index if reader else site_id
        indexed_posts = self.repository.count_documents(storage, text_site=text_site)
        indexed_chunks = self.repository.count_chunks(storage, text_site=text_site)
        last_sync_at = self.repository.last_sync_at(storage, text_site=text_site)
        active_run = self.repository.latest_active_sync(site_id)
        status = "ready" if indexed_chunks > 0 else "empty"
        if active_run is not None:
            status = "syncing"
        elif indexed_chunks == 0 and self.repository.latest_failed_sync(site_id) is not None:
            status = "failed"

        coverage_evidence = self.repository.coverage_evidence(storage, text_site=text_site)
        post_type_counts = coverage_evidence["post_type_counts"]
        source_type_counts = coverage_evidence["source_type_counts"]
        stale_count = int(coverage_evidence["stale_document_count"])
        comparable_count = int(
            coverage_evidence["staleness_comparable_document_count"]
        )
        coverage = {
            "indexed_posts": indexed_posts,
            "indexed_chunks": indexed_chunks,
            "truncated_documents": self.repository.count_truncated_documents(
                storage, text_site=text_site,
            ),
            "last_sync_at": _serialize_datetime(last_sync_at),
            "has_stale_content": (
                stale_count > 0 if comparable_count > 0 else None
            ),
            "stale_document_count": stale_count,
            "staleness_comparable_document_count": comparable_count,
            "coverage_basis": "cloud_index_counts_without_whole_site_denominator",
            "post_type_counts": post_type_counts,
            "source_type_counts": source_type_counts,
            "post_type_coverage": {},
            "source_type_coverage": {},
        }
        stored_docs, stored_chunks = self.repository.site_storage(site_id)
        coverage["quota"] = self._quota_snapshot(
            indexed_posts=stored_docs,
            indexed_chunks=stored_chunks,
        )
        if include_coverage:
            # A ratio needs the WordPress-side total as denominator.  Returning
            # null here is intentional until that manifest is supplied; the
            # indexed counts above remain useful and auditable.
            coverage["post_type_coverage"] = {
                post_type: None for post_type in sorted(post_type_counts)
            }
            coverage["source_type_coverage"] = {
                source_type: None for source_type in sorted(source_type_counts)
            }
        if requested_post_ids:
            coverage["indexed_post_ids"] = self.repository.indexed_post_ids(
                text_site,
                requested_post_ids,
            )
            coverage["indexed_post_ids_requested"] = len(requested_post_ids)

        progress = self._status_progress(
            status=status,
            coverage=coverage,
            active_run=active_run,
        )

        result = {
            "artifact_type": "site_knowledge_status",
            "composition_role": "site_knowledge_status",
            "contract_version": SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_STATUS_ABILITY],
            "status": status,
            "coverage": coverage,
            "progress": progress,
            "maintenance": {
                "contract_version": "site_knowledge_maintenance.v1",
                "status": "not_required", "action": "none", "automatic": True,
                "request_id": "", "target_embedding_space_id": self.embedding_space_id,
                "completed_batches": 0, "total_batches": 0, "last_error_code": "",
            },
            "media_evidence_items": [
                _serialize_media_evidence_document(document)
                for document in self.repository.media_evidence_documents(
                    site_id=site_id,
                    attachment_ids=media_attachment_ids,
                )
            ],
            "active_run": _serialize_active_run(active_run) if active_run is not None else {},
            "ownership": _site_knowledge_ownership_contract(),
            "truth_boundaries": _site_knowledge_truth_boundaries(),
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }
        managed_delivery = self.settings.environment == "production" or bool(
            reader and reader.development_policy
        )
        if (managed_delivery or media_access) and (
            include_coverage or (media_access and (media_page or media_attachment_ids))
        ):
            # Keep the binding for free withdrawals and outstanding receipts. A temporary
            # paid pause must not be interpreted as rejection of the site's capture.
            delivery = site_delivery_state(
                self.repository.session, self.settings, site_id, reader, media_access
            )
            # A media-only development site can resolve a pre-grant article capture
            # as unbound. Never make that claim on behalf of a legacy reader.
            if include_coverage and (managed_delivery or reader is None):
                result["delivery_state"] = delivery
            if media_access and delivery["media"] != "ready":
                media_access.update(enabled=False, native_search=False)
        if media_access and (include_coverage or media_page or media_attachment_ids):
            result["media_delivery"] = media_access
        if include_coverage:
            result["article_delivery"] = {
                "site_id": site_id,
                "environment": self.settings.environment,
                "native_search": bool(reader and reader.native_search and reader.rank_price is None
                                      and self.settings.site_knowledge_vector_backend
                                      in {"postgres_json", "zilliz_cloud"}),
                "enabled": bool(reader and reader.incremental
                                and self.settings.site_knowledge_vector_backend in {
                                    "postgres_json", "zilliz_cloud"
                                }),
            }
        if source_items is not None:
            observed_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            result["source_presence"] = {
                "status": "complete",
                "storage_scope": "relational_index",
                "observed_at": observed_at,
                "requested_count": len(source_items),
                "items": self.repository.source_presence(
                    site_id=storage, source_items=source_items, text_site=text_site
                ),
            }
        if media_page is not None:
            after, limit = media_page
            identities = self.repository.media_source_ids(
                storage, after_source_id=after, limit=limit + 1
            )
            has_more = len(identities) > limit
            result["media_source_page"] = {
                "status": "complete",
                "storage_scope": "relational_index",
                "observed_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "after_source_id": after,
                "limit": limit,
                "source_ids": identities[:limit],
                "has_more": has_more,
                "next_after_source_id": identities[limit - 1] if has_more else 0,
            }
        return result

    def _reference_reader(
        self, site_id: str, payload: dict[str, Any], query: str,
    ) -> ArticleEmbeddingGrant:
        run = self.budget_run
        reader = self._text_reader(site_id)
        if (not run or run.site_id != site_id or not reader or not reader.managed
                or self.settings.environment not in {"development", "test"}
                or not is_reference_query(payload) or reader.retrieval != "milvus"
                or reader.binding != self._publication_binding()):
            raise SiteKnowledgeBackendError("site_knowledge.index_not_ready", "Invalid reader")
        policy = run.policy_json or {}
        answer = (run.ability_name == "npcink-cloud/connector-runtime" and reader.site_answer
                  and policy.get(ANSWER_QUERY) == hashlib.sha256(query.encode()).hexdigest())
        reference = (run.ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY and reader.reference_search
                     and ANSWER_QUERY not in policy and not reader.development_policy)
        price = reader.quote(self.repository.session, site_id)
        if not (answer or reference) or not price or price != policy.get("embedding_price_cny"):
            raise SiteKnowledgeBackendError("site_knowledge.scope_invalid", "Reader changed")
        return reader

    def search(
        self,
        *,
        site_id: str,
        input_payload: dict[str, Any],
        run_id: str,
    ) -> dict[str, Any]:
        self._reset_embedding_attempts(run_id)
        search_started = time.perf_counter()
        query = _normalize_search_query(input_payload.get("query"))
        if not query:
            raise SiteKnowledgeContractViolation(
                "site_knowledge.query_required",
                "site knowledge search query is required",
            )
        intent = str(input_payload.get("intent") or "site_search").strip()
        if intent not in ALLOWED_SEARCH_INTENTS:
            intent = "site_search"
        native_articles = input_payload.get("search_surface") == NATIVE_ARTICLES_SURFACE
        max_results = coerce_positive_int(
            input_payload.get("max_results"),
            default=5 if native_articles else 8,
            maximum=50 if native_articles else 20,
        )
        result_granularity = _normalize_result_granularity(input_payload.get("result_granularity"))
        if intent == "related_content":
            result_granularity = "document"
        evidence_policy = _resolve_evidence_policy(input_payload.get("evidence_policy"))
        filters = input_payload.get("filters")
        filters = filters if isinstance(filters, dict) else {}
        post_types = _filter_string_list(filters.get("post_types"), allowed=PUBLIC_POST_TYPES)
        statuses = _filter_string_list(filters.get("status"), allowed=PUBLIC_POST_STATUSES)
        source_types = _filter_string_list(filters.get("source_types"), allowed=PUBLIC_SOURCE_TYPES)
        if not source_types:
            source_types = ["post", "page"]
        reject_comment_search(filters)
        current_post_id = _coerce_int(input_payload.get("current_post_id"), default=0)
        source_passages = normalize_source_passages(input_payload.get("source_passages"))

        index_site = site_id
        if self.article_index:
            # This run already carries an authenticated, price-frozen index binding.
            index_site = self.article_index
        elif {"post", "page"}.intersection(source_types):
            index_site = self.text_site(site_id)
            # An ungranted text-only query stops at scope_required below. Never
            # construct a generic vector client to check a scoped permission.
            if index_site != site_id and set(source_types) - {"post", "page"}:
                raise SiteKnowledgeBackendError(
                    "site_knowledge.unsupported_search", "Incompatible source spaces"
                )
        indexed_embedding_models = self.repository.list_embedding_models(
            index_site,
            source_types=source_types,
        )
        retrieval_readiness = _embedding_space_readiness(
            indexed_embedding_models=indexed_embedding_models,
            query_embedding_model=self.embedding_space_id,
            requires_semantic_embedding=intent == "media_library_search",
        )
        if (not indexed_embedding_models and self.budget_run is not None
                and ANSWER_QUERY in (self.budget_run.policy_json or {})):
            return {"status": "empty_index", "results": [], "evidence_gate": {"status": "failed"}}
        if index_site != site_id and not self.article_index:
            # Resolving storage does not authorize a query, even with identical models.
            retrieval_readiness.update(status="scope_required", action="none")
        if retrieval_readiness["status"] in {
            "scope_required",
            "embedding_space_mismatch",
            "semantic_embedding_required",
        }:
            if native_articles:
                raise SiteKnowledgeBackendError(
                    "site_knowledge.index_not_ready", "article index is not ready"
                )
            workflow_support = _workflow_support_for_intent(intent)
            evidence_gate = _evidence_gate([], evidence_policy)
            return {
                "artifact_type": "site_knowledge_results",
                "composition_role": "site_knowledge_context",
                "status": "not_ready",
                "intent": intent,
                "workflow_support": workflow_support,
                "agent_handoff": _agent_handoff_for_search(
                    intent=intent,
                    workflow_support=workflow_support,
                    evidence_gate=evidence_gate,
                    results=[],
                ),
                "evidence_gate": evidence_gate,
                "rerank": {
                    "status": "skipped",
                    "reason": retrieval_readiness["status"],
                    "candidate_count": 0,
                },
                "retrieval_readiness": retrieval_readiness,
                "result_granularity": result_granularity,
                "result_grouping": {
                    "strategy": (
                        "best_ranked_chunk_per_document"
                        if result_granularity == "document"
                        else "ranked_chunks"
                    ),
                    "candidate_count": 0,
                    "returned_count": 0,
                    "duplicate_chunks_collapsed": 0,
                    "duplicate_media_collapsed": 0,
                    "ranking_strategy": _ranking_strategy_for_intent(intent),
                },
                "results": [],
                "write_posture": "suggestion_only",
                "direct_wordpress_write": False,
            }

        if self.embedding_provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID:
            if intent == "media_library_search" or "media" in source_types:
                raise SiteKnowledgeBackendError(
                    "site_knowledge.unsupported_search", "remote text search only"
                )
            self._require_sql_authority()
            self._require_embedding_pricing()
        binding = article_projection.search_binding(self.budget_run, native=native_articles)
        reader = None
        kinds: tuple[str, ...] = ("post",)
        if (not native_articles and self.article_index
                and self.embedding_provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
                and self.settings.site_knowledge_vector_backend == "zilliz_cloud"):
            reader = self._reference_reader(site_id, input_payload, query)
            binding = reader.binding
            kinds = tuple(k for k in ("post", "page") if k in source_types
                          and (not post_types or k in post_types) and (k == "post" or reader.pages))
            if not kinds:
                raise SiteKnowledgeBackendError("site_knowledge.scope_invalid", "No allowed type")
        if (native_articles and binding is not None and not indexed_embedding_models
                and article_projection.policy_projection(self.settings, binding)):
            article_projection.verify_empty_search(
                self.repository.session, self.settings, site_id, binding
            )
            return self._native_article_response(
                query=query, results=[], evidence_policy=evidence_policy, limit=max_results,
            )
        projection = (
            article_projection.ready(self.repository.session, self.settings, site_id, binding)
            if binding is not None
            else None
        )
        sql_search = (
            self.settings.environment in {"development", "test"}
            and self.settings.site_knowledge_vector_backend == "postgres_json"
            and (not native_articles or self.settings.environment == "test")
        )
        # SQL authority above rules out a generic backend for paid article queries.
        # Independent readers must also have a ready, purpose-authorized projection.
        if (self.embedding_provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
                and projection is None and not sql_search):
            raise SiteKnowledgeBackendError(
                "site_knowledge.index_not_ready", "vector index is not ready"
            )

        def verify_reference() -> None:
            if reader is not None:
                if reader != self._reference_reader(site_id, input_payload, query):
                    raise SiteKnowledgeBackendError("site_knowledge.scope_invalid", "Stale grant")
                article_projection.require_ready(
                    self.repository.session, self.settings, site_id, reader.binding
                )

        embedding_started = time.perf_counter()
        query_embedding = self._embed_text(
            query,
            site_id=site_id,
            run_id=run_id,
            ability_name=SITE_KNOWLEDGE_SEARCH_ABILITY,
        )
        embedding_ms = round((time.perf_counter() - embedding_started) * 1000, 1)
        retrieval_started = time.perf_counter()
        results = None if projection is not None else self._search_vector_backend(
            site_id=index_site,
            query_embedding=query_embedding,
            post_types=post_types,
            statuses=statuses or ["publish"],
            source_types=source_types,
            current_post_id=current_post_id,
            max_results=max_results,
            intent=intent,
            query=query,
        )
        if results is None:
            scored = []
            if projection is not None:
                verify_reference()
                chunks, scores = article_projection.candidates(
                    self.repository.session, projection, index_site, query_embedding,
                    query, _article_terms(query), current_post_id, kinds=kinds,
                )
                verify_reference()
            elif sql_search:
                chunks = self.repository.list_search_chunks(
                    site_id=index_site,
                    post_types=post_types,
                    statuses=statuses or ["publish"],
                    source_types=source_types,
                    current_post_id=current_post_id,
                    limit=MAX_EXPLICIT_SQL_SEARCH_CHUNKS,
                    omit_vectors=False,
                )
                scores = None
            else:
                raise SiteKnowledgeBackendError(
                    "site_knowledge.index_not_ready",
                    "vector index is not ready",
                )
            for chunk in chunks:
                if scores is not None:
                    score = scores[chunk.id]
                else:
                    embedding = chunk.embedding_json
                    score = cosine_similarity(
                        query_embedding,
                        [float(v) for v in embedding] if isinstance(embedding, list) else [],
                    )
                lexical_bonus = (
                    0.0
                    if intent
                    in {
                        "media_library_search",
                        "internal_links",
                        "related_content",
                    }
                    else _lexical_bonus(query, chunk.chunk_text, chunk.title)
                )
                scored.append((min(1.0, score + lexical_bonus), chunk))

            scored.sort(key=lambda item: (-item[0], item[1].post_id, item[1].chunk_index))
            results = [
                _serialize_search_result(
                    post_id=chunk.post_id,
                    source_type=chunk.source_type,
                    source_id=chunk.source_id,
                    parent_post_id=chunk.parent_post_id or 0,
                    chunk_index=chunk.chunk_index,
                    title=chunk.title,
                    url=chunk.url,
                    chunk_text=chunk.chunk_text,
                    score=score,
                    intent=intent,
                    query=query,
                )
                for score, chunk in scored
            ]
        retrieval_ms = round((time.perf_counter() - retrieval_started) * 1000, 1)
        if native_articles:
            response = self._native_article_response(
                query=query, results=results, evidence_policy=evidence_policy, limit=max_results,
            )
            self._log_search_timing(
                run_id=run_id,
                input_payload=input_payload,
                intent=intent,
                embedding_ms=embedding_ms,
                retrieval_ms=retrieval_ms,
                total_ms=round((time.perf_counter() - search_started) * 1000, 1),
            )
            return response
        results = self._enrich_search_reference_metadata(
            site_id=index_site,
            intent=intent,
            results=results,
            source_passages=source_passages,
        )
        results, rerank, result_grouping = self._prepare_search_results(
            intent=intent,
            query=query,
            results=results,
            evidence_policy=evidence_policy,
            max_results=max_results,
            result_granularity=result_granularity,
        )
        workflow_support = _workflow_support_for_intent(intent)
        evidence_gate = _evidence_gate(results, evidence_policy)
        self._log_search_timing(
            run_id=run_id,
            input_payload=input_payload,
            intent=intent,
            embedding_ms=embedding_ms,
            retrieval_ms=retrieval_ms,
            total_ms=round((time.perf_counter() - search_started) * 1000, 1),
        )

        return {
            "artifact_type": "site_knowledge_results",
            "composition_role": "site_knowledge_context",
            "status": "ready",
            "intent": intent,
            "workflow_support": workflow_support,
            "agent_handoff": _agent_handoff_for_search(
                intent=intent,
                workflow_support=workflow_support,
                evidence_gate=evidence_gate,
                results=results,
            ),
            "evidence_gate": evidence_gate,
            "rerank": rerank,
            "retrieval_readiness": retrieval_readiness,
            "result_granularity": result_granularity,
            "result_grouping": result_grouping,
            "results": results,
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }

    def _build_chunks(
        self,
        document: dict[str, object],
        *,
        site_id: str,
        run_id: str,
        ability_name: str,
        max_chunks: int | None = None,
        defer_embedding: bool = False,
    ) -> list[dict[str, object]]:
        if max_chunks is not None and max_chunks <= 0:
            return []
        if self.local_multimodal_embedding and document.get("source_type") == "media":
            from app.domain.site_knowledge.media_embedding import load_media_embedding_image

            image = load_media_embedding_image(
                document, session=self.repository.session, settings=self.settings, site_id=site_id
            )
            return [{
                "chunk_index": 0,
                "chunk_text": str(document.get("content_excerpt") or document.get("title") or ""),
                "embedding": self._embed_text_with_provider(
                    "", site_id=site_id, run_id=run_id, ability_name=ability_name,
                    image_base64=image,
                ),
                "embedding_model": self.embedding_space_id,
                "metadata": {
                    "source": "wordpress_public_image",
                    "content_hash": str(document.get("content_hash") or ""),
                    "embedding_input": "image_pixels.v1",
                },
            }]
        source_text = "\n\n".join(
            part
            for part in (
                str(document.get("title") or ""),
                "" if document.get("projected_text") else str(document.get("excerpt") or ""),
                str(document.get("content_excerpt") or ""),
            )
            if part.strip()
        )
        source_text = " ".join(source_text.split())
        if not source_text:
            return []

        chunks: list[dict[str, object]] = []
        chunk_limit = MAX_CHUNKS_PER_DOCUMENT
        if max_chunks is not None:
            chunk_limit = max(0, min(MAX_CHUNKS_PER_DOCUMENT, int(max_chunks)))
        if chunk_limit <= 0:
            return []
        start = 0
        while start < len(source_text):
            if len(chunks) >= chunk_limit:
                break
            text = source_text[start : start + MAX_CHUNK_CHARS].strip()
            if text:
                chunks.append(
                    {
                        "chunk_index": len(chunks),
                        "chunk_text": text,
                        "embedding": None if defer_embedding else self._embed_text(
                            text,
                            site_id=site_id,
                            run_id=run_id,
                            ability_name=ability_name,
                        ),
                        "embedding_model": self.embedding_space_id,
                        "metadata": {
                            "source": "wordpress_public_excerpt",
                            "content_hash": str(document.get("content_hash") or ""),
                            "content_truncated": bool(document.get("content_truncated")),
                            "max_content_chars": MAX_DOCUMENT_CONTENT_CHARS,
                            "max_chunks": MAX_CHUNKS_PER_DOCUMENT,
                            "effective_max_chunks": chunk_limit,
                        },
                    }
                )
            if start + MAX_CHUNK_CHARS >= len(source_text):
                return chunks
            start += MAX_CHUNK_CHARS - CHUNK_OVERLAP_CHARS
        if len(chunks) >= chunk_limit:
            for chunk in chunks:
                metadata = chunk.get("metadata")
                if isinstance(metadata, dict):
                    metadata["chunk_limit_truncated"] = True
                    metadata["max_chunks"] = MAX_CHUNKS_PER_DOCUMENT
                    metadata["effective_max_chunks"] = chunk_limit
        return chunks

    def _embed_text(
        self,
        text: str,
        *,
        site_id: str,
        run_id: str,
        ability_name: str,
    ) -> list[float]:
        if self.embedding_provider_id == "deterministic":
            return embed_text_deterministic(text, dimensions=self.embedding_dimensions)
        return self._embed_text_with_provider(
            text,
            site_id=site_id,
            run_id=run_id,
            ability_name=ability_name,
        )

    def _reset_embedding_attempts(self, run_id: str) -> None:
        self._embedding_attempt_run_id = str(run_id or "")
        self._embedding_attempt_index = 0
        self._local_embedding_route: ProviderRoute | None = None

    def _embedding_source(self) -> ProviderConnection | None:
        # Resolve uniqueness once per operation. Only the dedicated slot needs a secret check.
        rows = self.repository.session.scalars(
            select(ProviderConnection)
            .where(ProviderConnection.enabled.is_(True))
            .options(defer(ProviderConnection.secret_ciphertext))
            .execution_options(populate_existing=True)
        )
        sources = execution_connections_by_provider(rows).get(self.embedding_provider_id, [])
        return sources[0] if len(sources) == 1 else None

    def _local_embedding_binding(self) -> ProviderRoute | None:
        row = self._embedding_source()
        if row is None or not is_local_preview_embedding_connection(self.settings, row):
            return None
        config = row.config_json or {}
        if (
            row.connection_id == SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID
            and row.source_role == "execution_source"
            and row.provider_type == config.get("kind", row.provider_type) == "openai_compatible"
            and not row.secret_ciphertext
            and config.get("secretless") is True
            and config.get("site_knowledge_model_id") == self.embedding_model
            and all(
                isinstance(config.get(key), list) and value in config[key]
                for key, value in (
                    ("capability_ids", "embedding"),
                    ("runtime_profile_ids", "embed.default"),
                    ("model_ids", self.embedding_model),
                )
            )
        ):
            return provider_connection_route(row)
        return None

    def _verified_local_embedding(self, provider: ProviderAdapter) -> ProviderRoute | None:
        route = self._local_embedding_route or self._local_embedding_binding()
        if (
            route is not None
            and self.local_multimodal_embedding
            and self.embedding_dimensions == SITE_KNOWLEDGE_LOCAL_PREVIEW_DIMENSIONS
            and type(provider) is OpenAIProviderAdapter
            and getattr(provider, "provider_connection_id", None)
            == SITE_KNOWLEDGE_LOCAL_PREVIEW_CONNECTION_ID
            and getattr(provider, "connection_route", None) == route
            and provider.provider_id == self.embedding_provider_id
            and provider.base_url == SITE_KNOWLEDGE_LOCAL_PREVIEW_BASE_URL
            and provider.allow_http_without_api_key
            and not provider.api_key
            and not provider.extra_headers
            and provider.transport is None
        ):
            return route
        return None

    def _embed_remote_refresh(
        self, site_id: str, source_site: str, run_id: str, pending: list[dict[str, Any]]
    ) -> None:
        # Reuse only exact inputs in the same published revision and model space.
        # A metadata-only edit still publishes the new URL, taxonomy and chunk metadata.
        for document in pending:
            if document["source_type"] not in ("post", "page"):
                continue
            previous = self.repository.article_segments(
                site_id, document["source_id"], self.embedding_space_id, MAX_CHUNKS_PER_DOCUMENT,
                source_type=document["source_type"],
            )
            for vector in previous.values():
                if not (
                    isinstance(vector, list) and len(vector) == VL_DIMENSIONS
                    and all(type(x) in (int, float) and math.isfinite(x) for x in vector)
                    and 0 < math.hypot(*vector) < math.inf
                ):
                    raise SiteKnowledgeBackendError(
                        "site_knowledge.index_not_ready", "Invalid stored article vector"
                    )
            for chunk in document["chunks"]:
                chunk["embedding"] = previous.get((chunk["chunk_index"], chunk["chunk_text"]))
        for document in pending:
            for chunk in document["chunks"]:
                if chunk["embedding"] is None:
                    chunk["embedding"] = self._embed_text(
                        chunk["chunk_text"], site_id=source_site, run_id=run_id,
                        ability_name=SITE_KNOWLEDGE_SYNC_ABILITY,
                    )

    def _publish_remote_refresh(self, site_id: str, pending: list[dict[str, Any]]) -> None:
        session = self.repository.session
        begin_sqlite_write(session)
        run = self.budget_run
        assert run is not None and run.policy_json is not None
        quote = run.policy_json["embedding_price_cny"]
        session.refresh(run, with_for_update=True)
        if (
            run.cancel_requested_at
            or run.status != "running"
            or not isinstance(run.policy_json, dict)
            or run.policy_json.get("embedding_price_cny") != quote
        ):
            raise SiteKnowledgeBackendError(
                "site_knowledge.refresh_incomplete", "parent run changed"
            )
        site = session.get(Site, site_id, with_for_update=True, populate_existing=True)
        if not site or not self.account_id or site.account_id != self.account_id:
            raise SiteKnowledgeBackendError(
                "site_knowledge.site_changed", "site assignment changed"
            )
        before_account_docs = self.repository.lock_account_and_count_documents(
            self.account_id, exclude_source_type="media"
        )
        self._require_sql_authority()
        self._require_embedding_pricing()
        source = run.site_id
        if self.article_index and article_projection.policy_projection(
            self.settings, self._publication_binding()
        ):
            article_projection.prepare_write(
                session, self.settings, source, self._publication_binding(), publish=True
            )
        before_docs, before_chunks = self.repository.site_storage(source, lock=True)
        for document in pending:
            # A WordPress ID has one current type. Replace its old root only at
            # publication, never while a new vector is in flight or after failure.
            if self.article_index and document["source_type"] in ("post", "page"):
                self.repository.delete_source_index(
                    site_id=site_id, source_id=document["source_id"],
                    source_type="page" if document["source_type"] == "post" else "post",
                )
            self.repository.upsert_document_with_chunks(**document)
        after_docs, after_chunks = self.repository.site_storage(source)
        if (
            after_docs > max(
                before_docs, self.settings.site_knowledge_max_indexed_documents_per_site
            )
            or after_chunks > max(
                before_chunks, self.settings.site_knowledge_max_indexed_chunks_per_site
            )
            or (
                self.account_vector_document_limit
                and self.repository.count_documents_for_account(
                    self.account_id,
                    exclude_source_type="media",
                )
                > max(before_account_docs, self.account_vector_document_limit)
            )
        ):
            raise SiteKnowledgeBackendError(
                "site_knowledge.capacity_exhausted", "index quota changed"
            )

    def _publication_binding(self) -> dict[str, Any]:
        policy = (self.budget_run.policy_json or {}) if self.budget_run is not None else {}
        binding = policy.get(ARTICLE_SPACE, {})
        if isinstance(binding, dict) and isinstance(self.article_index, str):
            if self.article_index == "" and "index" not in binding:
                return {}
            if self.article_index.strip() and binding.get("index") == self.article_index:
                return binding
        raise SiteKnowledgeBackendError(
            "provider.budget_configuration_missing", "Unverified publication backend"
        )

    def _require_sql_authority(self) -> None:
        # The generic backend may publish before SQL commit. A scoped article projection
        # instead runs after commit and is independent of model pricing.
        binding = self._publication_binding()
        backend = self.settings.site_knowledge_vector_backend
        scoped = backend == "zilliz_cloud" and binding.get("retrieval") == "milvus"
        if (backend == "postgres_json" or scoped) and self.vector_backend is None:
            return
        raise SiteKnowledgeBackendError(
            "provider.budget_configuration_missing", "Unverified publication backend"
        )

    def _require_embedding_pricing(self) -> None:
        run = self.budget_run
        if (
            self.remote_execution is None
            or run is None
            or self.embedding_space_id != VL_SPACE_ID
            or self.embedding_dimensions != VL_DIMENSIONS
            or self.settings.site_knowledge_vector_metric_type != VL_METRIC
            or not isinstance(run.policy_json, dict)
            or not isinstance(run.policy_json.get("embedding_price_cny"), dict)
        ):
            raise SiteKnowledgeBackendError(
                "provider.budget_configuration_missing",
                "remote embedding requires a frozen text price",
            )
        source = self._embedding_source()
        if source is None:
            raise SiteKnowledgeBackendError(
                "provider.budget_configuration_missing", "missing vector source"
            )
        if ARTICLE_SPACE in run.policy_json:
            binding = run.policy_json[ARTICLE_SPACE]
            verified = isinstance(binding, dict) and binding.get("space") == VL_SPACE_ID and (
                binding.get("account") == account_revision(source)
                and binding.get("index", "") == self.article_index
            )
        else:
            verified = matches_vl_profile(source)
        if (
            not verified
            or provider_connection_route(source).identity
            != run.policy_json["embedding_price_cny"].get("route")
        ):
            raise SiteKnowledgeBackendError(
                "provider.budget_configuration_missing", "ambiguous vector source"
            )
        if any(
            model != self.embedding_space_id
            for model in self.repository.list_embedding_models(self.article_index or run.site_id)
        ):
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_space_mismatch", "different index space"
            )

    def _embed_text_with_provider(
        self,
        text: str,
        *,
        site_id: str,
        run_id: str,
        ability_name: str,
        image_base64: str = "",
    ) -> list[float]:
        provider = self.providers.get(self.embedding_provider_id)
        if provider is None:
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_provider_missing",
                "site knowledge embedding provider is not configured",
            )
        model_id = self.embedding_model
        provider_request = ProviderExecutionRequest(
            run_id=run_id,
            site_id=site_id,
            ability_name=ability_name,
            profile_id="site-knowledge.managed",
            execution_kind="embedding",
            model_id=model_id,
            instance_id=f"{self.embedding_provider_id}-site-knowledge-embedding",
            endpoint_variant=(
                "ollama_embeddings" if self.local_multimodal_embedding else "embeddings"
            ),
            trace_id=run_id,
            input_payload={"image_base64": image_base64} if image_base64 else {"text": text},
            policy={"storage_mode": "result_only"},
            timeout_ms=max(1, int(self._embedding_timeout_seconds() * 1000)),
            budget_attempt_id=self._next_embedding_attempt_id(run_id),
        )
        if self.embedding_provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID:
            if (self.remote_execution is None or self.budget_run is None
                    or self.budget_run.policy_json is None):
                raise SiteKnowledgeBackendError(
                    "provider.budget_configuration_missing", "standalone run required"
                )
            try:
                result = self.remote_execution.execute_embedding_segment(
                    database_url=self.settings.database_url, request=provider_request,
                    frozen_quote=self.budget_run.policy_json["embedding_price_cny"],
                )
            except ProviderExecutionError as error:
                raise SiteKnowledgeBackendError(
                    error.error_code, "remote embedding failed"
                ) from error
            return list(result.output["embedding"])
        if (
            self.budget_guard is None
            or self.budget_run is None
            or self.budget_run.run_id != run_id
            or self.budget_run.site_id != site_id
        ):
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_budget_context_missing",
                "local embedding requires a matching parent run",
            )
        route = self._verified_local_embedding(provider)
        if route is None:
            raise SiteKnowledgeBackendError(
                "provider.budget_configuration_missing",
                "local embedding connection is not verified",
            )
        if self._local_embedding_route is None:
            try:
                self.budget_guard.require_fresh_source_group(
                    session=self.repository.session,
                    run=self.budget_run,
                    provider_ids=(self.embedding_provider_id,),
                )
            except ProviderExecutionError as error:
                if error.error_code == PROVIDER_BUDGET_DISPATCH_REPLAYED:
                    raise SiteKnowledgeBackendError(
                        "site_knowledge.embedding_budget_replayed",
                        "site knowledge embedding budget replayed; dispatch is not retried",
                    ) from error
                raise SiteKnowledgeBackendError(error.error_code, error.message) from error
            self._local_embedding_route = route
        try:
            result = provider.execute(provider_request)
        except ProviderExecutionError as error:
            self._record_embedding_usage(provider_request, provider_error=error)
            raise SiteKnowledgeBackendError(
                error.error_code,
                "site knowledge embedding provider request failed",
            ) from error
        self._record_embedding_usage(provider_request, provider_result=result)

        embedding = result.output.get("embedding")
        if not isinstance(embedding, list):
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_invalid",
                "site knowledge embedding provider returned an invalid embedding",
            )
        try:
            vector = [float(value) for value in embedding]
        except (TypeError, ValueError, OverflowError) as error:
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_invalid", "Embedding must contain numeric values"
            ) from error
        if len(vector) != self.embedding_dimensions:
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_dimension_mismatch",
                "site knowledge embedding dimensions do not match configuration",
            )
        if not all(math.isfinite(value) for value in vector) or not any(vector):
            raise SiteKnowledgeBackendError(
                "site_knowledge.embedding_invalid", "Embedding must be finite and nonzero"
            )
        return vector

    def _next_embedding_attempt_id(self, run_id: str) -> str:
        normalized_run_id = str(run_id or "")
        if normalized_run_id != self._embedding_attempt_run_id:
            self._reset_embedding_attempts(normalized_run_id)
        self._embedding_attempt_index += 1
        if self._embedding_attempt_index == 1:
            # Keep the first slot compatible with an existing receipt for this run.
            return ""
        # Keep the persisted dispatch key short even when a caller's run_id is at
        # the 191-character storage limit. The ordinal is not a retry count and
        # no content is included in this identity.
        material = f"{normalized_run_id}:site-knowledge-embedding:{self._embedding_attempt_index}"
        return f"sk-embedding-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:24]}"

    def _record_embedding_usage(
        self,
        provider_request: ProviderExecutionRequest,
        *,
        provider_result: ProviderExecutionResult | None = None,
        provider_error: ProviderExecutionError | None = None,
    ) -> None:
        if self.embedding_usage_callback is None:
            return
        self.embedding_usage_callback(
            self.embedding_provider_id,
            provider_request,
            provider_result,
            provider_error,
        )

    def _embedding_timeout_seconds(self) -> float:
        if self.embedding_provider_id == SITE_KNOWLEDGE_LOCAL_PREVIEW_PROVIDER_ID:
            return float(self.settings.ollama_timeout_seconds)
        if self.embedding_provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID:
            return float(self.settings.siliconflow_timeout_seconds)
        raise SiteKnowledgeBackendError(
            "site_knowledge.embedding_provider_missing", "unsupported embedding provider"
        )

    def _prepare_search_results(
        self,
        *,
        intent: str,
        query: str,
        results: list[dict[str, object]],
        evidence_policy: dict[str, object],
        max_results: int,
        result_granularity: str,
    ) -> tuple[list[dict[str, object]], dict[str, object], dict[str, object]]:
        filtered = _apply_evidence_policy(results, evidence_policy)
        ranked = _rank_search_results_for_query(query, filtered)
        if intent == "media_library_search":
            ranked = rank_media_search_results(query, ranked)
        reranked, rerank = self._maybe_rerank_results(query=query, results=ranked)
        if intent == "internal_links":
            reranked = rank_internal_link_search_results(query, reranked)
        if intent == "related_content":
            reranked = rank_related_content_search_results(query, reranked)
        candidate_count = len(reranked)
        collapsed_count = 0
        duplicate_media_count = 0
        recommendation_quality: dict[str, object] = {
            "document_duplicates_collapsed": 0,
            "weak_candidates_suppressed": 0,
            "strong_or_review_candidates": 0,
        }
        if intent in {"internal_links", "related_content"}:
            reranked, recommendation_quality = apply_recommendation_quality_controls_v2(
                reranked,
                query=query,
                max_results=max_results,
            )
        if result_granularity == "document":
            reranked, collapsed_count = _collapse_search_results_by_document(reranked)
        if intent == "media_library_search":
            reranked, duplicate_media_count = collapse_media_search_duplicates(reranked)
        returned = reranked[:max_results]
        return (
            returned,
            rerank,
            {
                "strategy": (
                    "best_ranked_chunk_per_document"
                    if result_granularity == "document"
                    else "ranked_chunks"
                ),
                "candidate_count": candidate_count,
                "returned_count": len(returned),
                "duplicate_chunks_collapsed": collapsed_count,
                "duplicate_media_collapsed": duplicate_media_count,
                "recommendation_quality": recommendation_quality,
                "ranking_strategy": _ranking_strategy_for_intent(intent),
                **(
                    {"ranking_version": f"{intent}.v2"}
                    if intent in {"internal_links", "related_content"} else {}
                ),
            },
        )

    def _enrich_search_reference_metadata(
        self,
        *,
        site_id: str,
        intent: str,
        results: list[dict[str, object]],
        source_passages: list[str],
    ) -> list[dict[str, object]]:
        if intent not in {"internal_links", "related_content"}:
            return results
        metadata_by_post_id = self.repository.reference_metadata_for_post_ids(
            site_id=site_id,
            post_ids=[_coerce_int(result.get("post_id"), default=0) for result in results],
        )
        enriched: list[dict[str, object]] = []
        candidates = (
            _attach_source_anchor_evidence(
                results,
                intent=intent,
                source_passages=source_passages,
            )
            if intent == "internal_links"
            else results
        )
        for result in candidates:
            candidate = dict(result)
            post_id = _coerce_int(candidate.get("post_id"), default=0)
            metadata = metadata_by_post_id.get(post_id, {})
            candidate["taxonomies"] = _normalize_public_taxonomies(
                metadata.get("taxonomies") if isinstance(metadata, dict) else None
            )
            enriched.append(candidate)
        return enriched

    def _native_article_response(
        self,
        *,
        query: str,
        results: list[dict[str, object]],
        evidence_policy: dict[str, object],
        limit: int,
    ) -> dict[str, Any]:
        ranked = _rank_search_results_for_query(
            query, _apply_evidence_policy(results, evidence_policy)
        )
        for row in ranked:
            post_id = row.get("post_id")
            if (
                type(post_id) is not int
                or post_id <= 0
                or row.get("source_type") != "post"
                or type(row.get("source_id")) is not int
                or row["source_id"] != post_id
            ):
                raise SiteKnowledgeBackendError(
                    "site_knowledge.invalid_article", "invalid article identity"
                )
        documents, _ = _collapse_search_results_by_document(ranked)
        # Reserve at most one semantic slot; never enlarge the quoted batch.
        policy = (self.budget_run.policy_json or {}) if self.budget_run else {}
        bounded = ARTICLE_SPACE in policy and "rerank_price_cny" in policy
        start = sum(bool(r.get("exact_query_match")) for r in documents[:3]) if bounded else 0
        stop = 3 if bounded else len(documents)
        original = documents
        if bounded and stop - start >= 2:
            documents = _article_candidates(query, ranked, documents, stop)
        window = documents[start:stop]
        ordered: list[dict[str, object]]
        rank: dict[str, object]
        if documents and not window:
            ordered, rank = [], {"status": "skipped", "reason": "not_enough_candidates"}
        else:
            ordered, rank = self._maybe_rerank_results(query=query, results=window, articles=True)
        ordered = documents[:start] + ordered + documents[stop:]
        if bounded and rank.get("status") != "applied":
            ordered = original
        return {
            "status": "ready",
            "search_surface": NATIVE_ARTICLES_SURFACE,
            "intent": "site_search",
            "result_granularity": "document",
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
            "rerank": {**rank, "candidate_count": len(documents)},
            "results": [
                {key: row[key] for key in ("post_id", "source_id", "source_type")}
                for row in ordered[:limit]
            ],
        }

    def _maybe_rerank_results(
        self,
        *,
        query: str,
        results: list[dict[str, object]],
        articles: bool = False,
    ) -> tuple[list[dict[str, object]], dict[str, object]]:
        reranker: SiliconFlowSiteKnowledgeReranker | None = self.reranker
        if articles and not results:
            return [], {"status": "skipped", "reason": "no_candidates"}
        # A configured account alone does not opt native search into another call.
        if articles and self.budget_run is not None and (
            "rerank_price_cny" not in (self.budget_run.policy_json or {})
        ):
            return results, {"status": "disabled"}
        if reranker is None:
            if articles:
                return results, {"status": "disabled"}
            return results, {
                "status": "disabled",
                "provider": str(self.settings.site_knowledge_rerank_provider or "disabled"),
                "candidate_count": len(results),
            }

        exact_results = [result for result in results if bool(result.get("exact_query_match"))]
        semantic_results = [
            result for result in results if not bool(result.get("exact_query_match"))
        ]
        try:
            groups = [group for group in (exact_results, semantic_results) if group] or [[]]
            ordered: list[dict[str, object]] = []
            metadata: dict[str, object] = {}
            for group in groups:
                if articles and len(group) < 2:
                    ordered.extend(group)
                    continue
                if len(group) >= 2:
                    if self.remote_execution is None or self.budget_run is None:
                        raise SiteKnowledgeRerankError(
                            "site_knowledge.rerank_unavailable", "No run"
                        )
                    outcome = self.remote_execution.execute_rerank_group(
                        database_url=self.settings.database_url, parent=self.budget_run,
                        reranker=reranker, query=query, results=group,
                        group="exact" if group is exact_results else "semantic",
                    )
                else:
                    outcome = reranker.rerank(query=query, results=group)
                if articles:
                    info = outcome.metadata
                    if (
                        info.get("status") == "skipped"
                        and info.get("reason") == "not_enough_candidates"
                    ):
                        ordered.extend(group)
                        continue
                    originals = {row["post_id"]: row for row in group}
                    count = info.get("candidate_count")
                    if (
                        info.get("status") != "succeeded"
                        or info.get("provider") != self.settings.site_knowledge_rerank_provider
                        or len(outcome.results) != len(group)
                        or {r.get("post_id") for r in outcome.results} != originals.keys()
                        or type(count) is not int or not 2 <= count <= len(group)
                        or not all(row.get("reranked") is True for row in outcome.results[:count])
                    ):
                        raise SiteKnowledgeRerankError("invalid_response", "invalid ranking")
                    metadata = {"status": "applied", "provider": info["provider"]}
                    ordered.extend(originals[row["post_id"]] for row in outcome.results)
                    continue
                elif group is groups[0]:
                    metadata = dict(outcome.metadata)
                else:
                    metadata["semantic_candidate_count"] = len(group)
                    metadata["semantic_status"] = outcome.metadata.get("status")
                ordered.extend(outcome.results)
            if articles and not metadata:
                metadata = {"status": "skipped", "reason": "not_enough_candidates"}
            return ordered, metadata
        except SiteKnowledgeRerankError as error:
            if articles:
                return results, {
                    "status": "failed",
                    "reason": error.public_reason,
                    "fallback": "vector_order",
                }
            return results, {
                "status": "failed",
                "provider": str(self.settings.site_knowledge_rerank_provider or ""),
                "error_code": error.error_code,
                "candidate_count": len(results),
                "fallback": "vector_order",
            }

    def _sync_progress(
        self,
        *,
        status: str,
        stage: str,
        message: str,
        sync_mode: str,
        processed_documents: int = 0,
        total_documents: int = 0,
        accepted_documents: int = 0,
        indexed_documents: int = 0,
        indexed_chunks: int = 0,
        failed_documents: int = 0,
        skipped_documents: int = 0,
        skipped_due_to_quota: int = 0,
        unchanged_documents: int = 0,
        deleted_entries: int = 0,
        percent: int | None = None,
    ) -> dict[str, Any]:
        total = max(0, int(total_documents))
        processed = max(0, int(processed_documents))
        resolved_percent = (
            max(0, min(100, int(percent)))
            if percent is not None
            else (min(99, int(processed / total * 100)) if total > 0 else 0)
        )
        return {
            "status": status,
            "stage": stage,
            "message": message,
            "sync_mode": sync_mode,
            "processed_documents": processed,
            "total_documents": total,
            "accepted_documents": max(0, int(accepted_documents)),
            "indexed_documents": max(0, int(indexed_documents)),
            "indexed_chunks": max(0, int(indexed_chunks)),
            "failed_documents": max(0, int(failed_documents)),
            "skipped_documents": max(0, int(skipped_documents)),
            "skipped_due_to_quota": max(0, int(skipped_due_to_quota)),
            "unchanged_documents": max(0, int(unchanged_documents)),
            "deleted_entries": max(0, int(deleted_entries)),
            "percent": resolved_percent,
            "updated_at": _serialize_datetime(datetime.now(UTC)),
        }

    def _quota_snapshot(
        self,
        *,
        indexed_posts: int,
        indexed_chunks: int,
        skipped_documents: int = 0,
        skipped_due_to_quota: int = 0,
    ) -> dict[str, Any]:
        max_documents = int(self.settings.site_knowledge_max_indexed_documents_per_site)
        max_chunks = int(self.settings.site_knowledge_max_indexed_chunks_per_site)
        warning_ratio = float(self.settings.site_knowledge_quota_warning_ratio)
        document_utilization = indexed_posts / max_documents if max_documents > 0 else 1.0
        chunk_utilization = indexed_chunks / max_chunks if max_chunks > 0 else 1.0
        status = "ok"
        if skipped_due_to_quota > 0 or document_utilization >= 1.0 or chunk_utilization >= 1.0:
            status = "limited"
        elif document_utilization >= warning_ratio or chunk_utilization >= warning_ratio:
            status = "near_limit"
        elif indexed_posts == 0 and indexed_chunks == 0:
            status = "empty"

        return {
            "status": status,
            "indexed_documents": max(0, int(indexed_posts)),
            "indexed_chunks": max(0, int(indexed_chunks)),
            "max_indexed_documents_per_site": max_documents,
            "max_indexed_chunks_per_site": max_chunks,
            "max_sync_documents_per_run": int(
                self.settings.site_knowledge_max_sync_documents_per_run
            ),
            "max_sync_chunks_per_run": int(self.settings.site_knowledge_max_sync_chunks_per_run),
            "warning_ratio": warning_ratio,
            "document_utilization": round(max(0.0, document_utilization), 4),
            "chunk_utilization": round(max(0.0, chunk_utilization), 4),
            "skipped_documents": max(0, int(skipped_documents)),
            "skipped_due_to_quota": max(0, int(skipped_due_to_quota)),
        }

    def _emit_sync_progress(self, **progress: Any) -> None:
        if self.progress_callback is None:
            return
        payload = progress if "updated_at" in progress else self._sync_progress(**progress)
        self.progress_callback(payload)

    def _status_progress(
        self,
        *,
        status: str,
        coverage: dict[str, Any],
        active_run: Any | None,
    ) -> dict[str, Any]:
        if active_run is not None:
            progress = _progress_from_run(active_run)
            if progress:
                return progress
            stage = "queued" if active_run.status == "queued" else "preparing"
            return self._sync_progress(
                status=active_run.status,
                stage=stage,
                message=(
                    "Waiting for Cloud worker to start."
                    if stage == "queued"
                    else "Cloud indexing is running."
                ),
                sync_mode="refresh",
                percent=0,
            )
        if status == "ready":
            return self._sync_progress(
                status="completed",
                stage="completed",
                message="Index is ready for search.",
                sync_mode="refresh",
                processed_documents=int(coverage.get("indexed_posts") or 0),
                total_documents=int(coverage.get("indexed_posts") or 0),
                indexed_documents=int(coverage.get("indexed_posts") or 0),
                indexed_chunks=int(coverage.get("indexed_chunks") or 0),
                percent=100,
            )
        if status == "failed":
            return self._sync_progress(
                status="failed",
                stage="failed",
                message="Indexing failed. Refresh again or check Cloud logs.",
                sync_mode="refresh",
            )
        return self._sync_progress(
            status="empty",
            stage="not_started",
            message="Index has not been started yet.",
            sync_mode="refresh",
        )

    def _log_search_timing(
        self,
        *,
        run_id: str,
        input_payload: dict[str, Any],
        intent: str,
        embedding_ms: float,
        retrieval_ms: float,
        total_ms: float,
    ) -> None:
        # Development/test diagnostics only. Never emit this internal timing from production.
        if self.settings.environment not in {"development", "test"}:
            return
        logger.info(
            "site knowledge search timing run_id=%s surface=%s intent=%s "
            "embedding_ms=%s retrieval_ms=%s total_ms=%s",
            run_id,
            (
                NATIVE_ARTICLES_SURFACE
                if input_payload.get("search_surface") == NATIVE_ARTICLES_SURFACE
                else ""
            ),
            intent,
            embedding_ms,
            retrieval_ms,
            total_ms,
            extra={"run_id": run_id, "site_knowledge_timing": True},
        )

    def _search_vector_backend(
        self,
        *,
        site_id: str,
        query_embedding: list[float],
        post_types: list[str],
        statuses: list[str],
        source_types: list[str],
        current_post_id: int,
        max_results: int,
        intent: str,
        query: str,
    ) -> list[dict[str, object]] | None:
        backend: SiteKnowledgeVectorBackend | None = self.vector_backend
        if backend is None:
            return None
        initial_limit = min(max(1, max_results * 4), 80)
        hits = backend.search(
            site_id=site_id,
            query_embedding=query_embedding,
            post_types=post_types,
            statuses=statuses,
            source_types=source_types,
            current_post_id=current_post_id,
            limit=initial_limit,
        )
        initial_document_count = len(
            {(hit.source_type, hit.post_id) for hit in hits}
        )
        if (
            intent == "related_content"
            and initial_limit < 80
            and initial_document_count < max_results
        ):
            try:
                expanded_hits = backend.search(
                    site_id=site_id,
                    query_embedding=query_embedding,
                    post_types=post_types,
                    statuses=statuses,
                    source_types=source_types,
                    current_post_id=current_post_id,
                    limit=80,
                )
            except SiteKnowledgeBackendError:
                expanded_hits = []
            if (
                len({(hit.source_type, hit.post_id) for hit in expanded_hits})
                > initial_document_count
            ):
                hits = expanded_hits
        return [_serialize_vector_hit(hit, intent=intent, query=query) for hit in hits]

    def _sync_response(
        self,
        *,
        status: str,
        run_id: str,
        sync_mode: str,
        accepted_documents: int,
        indexed_documents: int,
        indexed_chunks: int,
        failed_documents: int,
        deleted_entries: int,
        truncated_documents: int = 0,
        skipped_documents: int = 0,
        skipped_due_to_quota: int = 0,
        unchanged_documents: int = 0,
        progress: dict[str, Any] | None = None,
        quota: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "artifact_type": "site_knowledge_sync_request",
            "composition_role": "site_knowledge_sync_request",
            "contract_version": SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_SYNC_ABILITY],
            "status": status,
            "run_id": run_id,
            "sync": {
                "sync_mode": sync_mode,
                "accepted_documents": accepted_documents,
                "indexed_documents": indexed_documents,
                "indexed_chunks": indexed_chunks,
                "failed_documents": failed_documents,
                "truncated_documents": truncated_documents,
                "skipped_documents": skipped_documents,
                "skipped_due_to_quota": skipped_due_to_quota,
                "unchanged_documents": unchanged_documents,
                "deleted_entries": deleted_entries,
            },
            "quota": quota if isinstance(quota, dict) else {},
            "progress": progress
            if isinstance(progress, dict)
            else self._sync_progress(
                status=status,
                stage="completed" if status == "completed" else status,
                message="Index is ready for search." if status == "completed" else "",
                sync_mode=sync_mode,
                processed_documents=indexed_documents + failed_documents,
                total_documents=accepted_documents + failed_documents,
                accepted_documents=accepted_documents,
                indexed_documents=indexed_documents,
                indexed_chunks=indexed_chunks,
                failed_documents=failed_documents,
                skipped_documents=skipped_documents,
                skipped_due_to_quota=skipped_due_to_quota,
                unchanged_documents=unchanged_documents,
                deleted_entries=deleted_entries,
                percent=100 if status == "completed" else None,
            ),
            "ownership": _site_knowledge_ownership_contract(),
            "truth_boundaries": _site_knowledge_truth_boundaries(),
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }


def _site_knowledge_ownership_contract() -> dict[str, str]:
    return {
        "source_content_owner": "local_wordpress_host",
        "delivery_bridge_owner": "cloud_addon",
        "index_execution_owner": "cloud_service",
        "index_lifecycle_owner": "cloud_service",
        "freshness_policy_owner": "cloud_service",
        "diagnostics_detail_owner": "cloud_service",
        "vector_storage_owner": "cloud_service",
        "embedding_execution_owner": "cloud_service",
        "approval_owner": "local_wordpress_host",
        "final_write_owner": "local_wordpress_host",
        "wordpress_write_owner": "local_wordpress_host",
    }


def _site_knowledge_truth_boundaries() -> dict[str, bool]:
    return {
        "cloud_is_index_truth": True,
        "cloud_is_freshness_truth": True,
        "cloud_is_diagnostics_truth": True,
        "cloud_is_wordpress_control_plane": False,
        "cloud_creates_wordpress_writes": False,
        "cloud_owns_local_approval": False,
        "cloud_owns_ability_registry": False,
        "cloud_owns_workflow_registry": False,
    }


def _normalize_public_document(document: dict[str, Any]) -> dict[str, object] | None:
    post_id = _coerce_int(document.get("post_id"), default=0)
    post_type = str(document.get("post_type") or "").strip().lower()
    post_status = str(document.get("post_status") or "").strip().lower()
    if (
        post_id <= 0
        or post_type not in PUBLIC_POST_TYPES
        or post_status not in PUBLIC_POST_STATUSES
    ):
        return None

    delivery_evidence = normalize_delivery_evidence(
        document.get("delivery_evidence"), document.get("content_excerpt", "")
    )
    projected = bool(
        delivery_evidence and delivery_evidence["projection_version"] == PUBLIC_TEXT_V3
    )
    # Validate already projected text before preserving escaped tutorial examples.
    if projected:
        if not valid_projected_text(document):
            raise SiteKnowledgeContractViolation(
                "site_knowledge.invalid_projection", "Expected public projected text"
            )
        title = " ".join(document["title"].split())[:500]
        content = " ".join(document["content_excerpt"].split())
        # Joining separate comparison expressions must not synthesize an HTML tag.
        if ">" in content:
            title = re.sub(r"<(?=/?[a-z][^>]*$)", "&lt;", title, flags=re.I)
    else:
        title = _normalize_site_knowledge_text(document.get("title"), max_chars=500)
        content = _normalize_site_knowledge_text(
            document.get("content_excerpt"), max_chars=None, remove_markup_noise=True
        )
    url = str(document.get("url") or "").strip()
    excerpt = _normalize_site_knowledge_text(
        document.get("excerpt"),
        max_chars=2000,
        remove_markup_noise=True,
    )
    content_excerpt = content[:MAX_DOCUMENT_CONTENT_CHARS]
    source_content_chars = len(content)
    indexed_content_chars = len(content_excerpt)
    taxonomies = _normalize_public_taxonomies(document.get("taxonomies"))
    content_hash = str(document.get("content_hash") or "").strip()
    if projected:
        # The summary is derived from this body. It is not a second embedding input.
        version = json.dumps([title, content_excerpt], ensure_ascii=False, separators=(",", ":"))
        content_hash = hashlib.sha256(version.encode()).hexdigest()
    elif not content_hash:
        taxonomy_hash_input = json.dumps(taxonomies, ensure_ascii=False, sort_keys=True)
        content_hash = hashlib.sha256(
            f"{title}|{excerpt}|{content_excerpt}|{taxonomy_hash_input}".encode()
        ).hexdigest()

    return {
        "post_id": post_id,
        "source_type": post_type,
        "source_id": post_id,
        "parent_post_id": post_id,
        "post_type": post_type,
        "post_status": post_status,
        "title": title,
        "url": url[:2000],
        "modified_gmt": str(document.get("modified_gmt") or "").strip()[:64],
        "excerpt": excerpt,
        "projected_text": projected,
        "content_excerpt": content_excerpt,
        "source_content_chars": source_content_chars,
        "indexed_content_chars": indexed_content_chars,
        "content_truncated": source_content_chars > indexed_content_chars,
        "delivery_evidence": delivery_evidence,
        "delivery_truncated": (
            delivery_evidence["truncated"] if delivery_evidence is not None else None
        ),
        "taxonomies": taxonomies,
        "content_hash": content_hash[:128],
    }


def _normalize_public_media(document: dict[str, Any]) -> dict[str, object] | None:
    attachment_id = _coerce_int(document.get("attachment_id"), default=0)
    mime_type = str(document.get("mime_type") or "").strip().lower()
    if attachment_id <= 0 or not mime_type.startswith("image/"):
        return None

    title = _normalize_site_knowledge_text(document.get("title"), max_chars=500)
    url = str(document.get("url") or "").strip()
    alt = _normalize_site_knowledge_text(document.get("alt"), max_chars=1000)
    caption = _normalize_site_knowledge_text(document.get("caption"), max_chars=2000)
    description = _normalize_site_knowledge_text(
        document.get("description"),
        max_chars=4000,
        remove_markup_noise=True,
    )
    visual_summary = _normalize_site_knowledge_text(
        document.get("visual_summary"),
        max_chars=2000,
        remove_markup_noise=True,
    )
    alt_text_basis = _normalize_site_knowledge_text(
        document.get("alt_text_basis"),
        max_chars=1500,
        remove_markup_noise=True,
    )
    visible_text_items = _filter_media_text_list(
        document.get("visible_text"),
        max_items=20,
        max_chars=200,
    )
    subject_tag_items = _filter_media_text_list(
        document.get("subject_tags"),
        max_items=30,
        max_chars=100,
    )
    visible_text = " ".join(visible_text_items)
    subject_tags = " ".join(subject_tag_items)
    content_excerpt = " ".join(
        part
        for part in (
            title,
            alt,
            caption,
            description,
            visual_summary,
            alt_text_basis,
            visible_text,
            subject_tags,
        )
        if part
    )[:MAX_DOCUMENT_CONTENT_CHARS]
    if not url or not content_excerpt:
        return None

    media_fingerprint = str(
        document.get("media_fingerprint") or document.get("content_hash") or ""
    ).strip()
    if not media_fingerprint:
        media_fingerprint = hashlib.sha256(
            f"{attachment_id}|{url}|{mime_type}|{content_excerpt}".encode()
        ).hexdigest()
    media_fingerprint = media_fingerprint[:128]
    content_hash = hashlib.sha256(f"{media_fingerprint}|{content_excerpt}".encode()).hexdigest()
    visual_evidence = _normalize_media_visual_evidence(
        document,
        visual_summary=visual_summary,
        alt_text_basis=alt_text_basis,
        visible_text=visible_text_items,
        subject_tags=subject_tag_items,
    )

    return {
        "post_id": attachment_id,
        "source_type": "media",
        "source_id": attachment_id,
        "parent_post_id": attachment_id,
        "post_type": "attachment",
        "post_status": "publish",
        "title": title or f"Media attachment {attachment_id}",
        "url": url[:2000],
        "modified_gmt": str(document.get("modified_gmt") or "").strip()[:64],
        "excerpt": visual_summary or alt or caption,
        "content_excerpt": content_excerpt,
        "source_content_chars": len(content_excerpt),
        "indexed_content_chars": len(content_excerpt),
        "content_truncated": False,
        "taxonomies": {"category": [], "post_tag": []},
        "content_hash": content_hash,
        "media_fingerprint": media_fingerprint,
        "source_artifact_id": str(document.get("source_artifact_id") or "")[:36],
        "visual_evidence": visual_evidence,
    }


def _normalize_media_visual_evidence(
    document: dict[str, Any],
    *,
    visual_summary: str,
    alt_text_basis: str,
    visible_text: list[str],
    subject_tags: list[str],
) -> dict[str, object]:
    has_visual_evidence = bool(visual_summary or alt_text_basis or visible_text or subject_tags)
    confidence = max(0.0, min(1.0, _coerce_float(document.get("confidence"), default=0.0)))
    return {
        "status": "ready" if has_visual_evidence else "metadata_only",
        "contract_version": (
            str(document.get("vision_contract_version") or "image_context_evidence.v1")[:128]
            if has_visual_evidence
            else ""
        ),
        "source": (
            str(document.get("vision_source") or "cloud_vision_model")[:64]
            if has_visual_evidence
            else ""
        ),
        "model_id": (
            str(document.get("vision_model_id") or document.get("model_id") or "")[:191]
            if has_visual_evidence
            else ""
        ),
        "run_id": (str(document.get("vision_run_id") or "")[:191] if has_visual_evidence else ""),
        "visual_summary": visual_summary,
        "alt_text_basis": alt_text_basis,
        "visible_text": visible_text,
        "subject_tags": subject_tags,
        "confidence": confidence,
        "uncertainty_flags": _filter_media_text_list(
            document.get("uncertainty_flags"),
            max_items=20,
            max_chars=100,
        ),
        "requires_human_visual_check": has_visual_evidence,
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }


def _serialize_media_evidence_document(document: Any) -> dict[str, object]:
    metadata = document.metadata_json if isinstance(document.metadata_json, dict) else {}
    visual_evidence = (
        metadata.get("visual_evidence") if isinstance(metadata.get("visual_evidence"), dict) else {}
    )
    return {
        "attachment_id": int(document.source_id),
        "media_fingerprint": str(metadata.get("media_fingerprint") or "")[:128],
        "content_hash": str(document.content_hash or "")[:128],
        "visual_evidence": visual_evidence,
        "last_indexed_at": _serialize_datetime(document.last_indexed_at),
    }


def _refresh_withdrawal_ids(
    payload: dict[str, Any],
    field: str,
    sync_mode: str,
) -> list[int]:
    if field not in payload:
        return []
    value = payload[field]
    if (
        sync_mode != "refresh"
        or not isinstance(value, list)
        or len(value) > MAX_SYNC_POST_IDS
        or any(type(item) is not int or item <= 0 for item in value)
    ):
        raise SiteKnowledgeContractViolation(
            "site_knowledge.invalid_refresh_withdrawal",
            "refresh withdrawals must be bounded positive integer source IDs",
        )
    return list(dict.fromkeys(value))


def _is_complete_media_refresh(
    *,
    sync_mode: str,
    post_ids: list[int],
    documents: list[Any],
    comments: list[Any],
    media_items: list[Any],
) -> bool:
    if sync_mode != "refresh" or documents or comments or not media_items:
        return False
    attachment_ids = {
        _coerce_int(item.get("attachment_id"), default=0)
        for item in media_items
        if isinstance(item, dict)
    }
    attachment_ids.discard(0)
    return bool(attachment_ids) and (not post_ids or attachment_ids == set(post_ids))


def _filter_media_text_list(value: Any, *, max_items: int, max_chars: int) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    seen: set[str] = set()
    for raw_item in value:
        item = _normalize_site_knowledge_text(
            raw_item,
            max_chars=max_chars,
            remove_markup_noise=True,
        )
        key = item.casefold()
        if not item or key in seen:
            continue
        items.append(item)
        seen.add(key)
        if len(items) >= max_items:
            break
    return items


def _normalize_public_taxonomies(value: Any) -> dict[str, list[str]]:
    raw_taxonomies = value if isinstance(value, dict) else {}
    normalized: dict[str, list[str]] = {"category": [], "post_tag": []}
    for taxonomy in normalized:
        raw_terms = raw_taxonomies.get(taxonomy)
        if not isinstance(raw_terms, list):
            continue
        seen: set[str] = set()
        for raw_term in raw_terms:
            term = _normalize_site_knowledge_text(
                raw_term,
                max_chars=80,
                remove_markup_noise=True,
            )
            key = term.casefold()
            if not term or key in seen:
                continue
            normalized[taxonomy].append(term)
            seen.add(key)
            if len(normalized[taxonomy]) >= 20:
                break
    return normalized


def _normalize_site_knowledge_text(
    value: Any,
    *,
    max_chars: int | None,
    remove_markup_noise: bool = False,
) -> str:
    text = html.unescape(str(value or ""))
    if remove_markup_noise:
        text = _remove_markup_noise(text)
    return " ".join(text.split())[:max_chars]


def _remove_markup_noise(text: str) -> str:
    cleaned = STYLE_SCRIPT_BLOCK_PATTERN.sub(" ", text)
    cleaned = HTML_TAG_PATTERN.sub(" ", cleaned)
    for _ in range(6):
        next_cleaned = CSS_RULE_PATTERN.sub(" ", cleaned)
        if next_cleaned == cleaned:
            break
        cleaned = next_cleaned
    return cleaned


def _coerce_post_ids(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    post_ids = []
    seen = set()
    for item in value:
        post_id = _coerce_int(item, default=0)
        if post_id <= 0 or post_id in seen:
            continue
        post_ids.append(post_id)
        seen.add(post_id)
        if len(post_ids) >= MAX_SYNC_POST_IDS:
            break
    return post_ids


def _filter_string_list(value: Any, *, allowed: frozenset[str]) -> list[str]:
    if not isinstance(value, list):
        return []
    results = []
    seen = set()
    for item in value:
        normalized = str(item or "").strip().lower()
        if normalized not in allowed or normalized in seen:
            continue
        results.append(normalized)
        seen.add(normalized)
        if len(results) >= MAX_SEARCH_FILTER_ITEMS:
            break
    return results


def _normalize_search_query(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_SEARCH_QUERY_CHARS]


def _resolve_evidence_policy(value: Any) -> dict[str, object]:
    policy = value if isinstance(value, dict) else {}
    min_score = _coerce_float(
        policy.get("min_score"),
        default=DEFAULT_EVIDENCE_MIN_SCORE,
    )
    min_score = max(0.0, min(1.0, min_score))
    required_sources = coerce_positive_int(
        policy.get("required_sources"),
        default=DEFAULT_REQUIRED_EVIDENCE_SOURCES,
        maximum=5,
    )
    no_hit_policy = str(policy.get("no_hit_policy") or "abstain").strip().lower()
    if no_hit_policy not in ALLOWED_NO_HIT_POLICIES:
        no_hit_policy = "abstain"
    return {
        "min_score": min_score,
        "required_sources": required_sources,
        "no_hit_policy": no_hit_policy,
    }


def _apply_evidence_policy(
    results: list[dict[str, object]],
    evidence_policy: dict[str, object],
) -> list[dict[str, object]]:
    min_score = _coerce_float(evidence_policy.get("min_score"), default=0.0)
    return [
        result for result in results if _coerce_float(result.get("score"), default=0.0) >= min_score
    ]


def _evidence_gate(
    results: list[dict[str, object]],
    evidence_policy: dict[str, object],
) -> dict[str, object]:
    required_sources = _coerce_int(evidence_policy.get("required_sources"), default=1)
    no_hit_policy = str(evidence_policy.get("no_hit_policy") or "abstain")
    passed = len(results) >= required_sources
    return {
        "status": "passed" if passed else "insufficient_evidence",
        "min_score": round(_coerce_float(evidence_policy.get("min_score"), default=0.0), 4),
        "required_sources": required_sources,
        "source_count": len(results),
        "no_hit_policy": no_hit_policy,
        "allows_site_grounded_assertion": passed,
        "guidance": (
            "Use returned site sources as grounding evidence."
            if passed
            else _insufficient_evidence_guidance(no_hit_policy)
        ),
    }


def _insufficient_evidence_guidance(no_hit_policy: str) -> str:
    if no_hit_policy == "fallback_to_general":
        return (
            "Do not present an unsupported site-specific claim; use general model "
            "knowledge only with an explicit uncertainty disclaimer."
        )
    if no_hit_policy == "return_empty":
        return (
            "Return no grounded answer because the site knowledge index had insufficient evidence."
        )
    return "Abstain or ask for more source material; do not invent site-specific facts."


def _coerce_float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_int(value: Any, *, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _serialize_datetime(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.isoformat()


def _progress_from_run(run: Any) -> dict[str, Any]:
    result_json = run.result_json if isinstance(run.result_json, dict) else {}
    progress = result_json.get("progress")
    return progress if isinstance(progress, dict) else {}


def _serialize_active_run(run: Any) -> dict[str, Any]:
    return {
        "run_id": str(run.run_id or ""),
        "status": str(run.status or ""),
        "started_at": _serialize_datetime(run.started_at),
        "processing_started_at": _serialize_datetime(run.processing_started_at),
    }


def _lexical_bonus(query: str, chunk_text: str, title: str) -> float:
    query_terms = {term for term in query.lower().split() if len(term) >= 2}
    if not query_terms:
        return 0.0
    haystack = f"{title} {chunk_text}".lower()
    matches = sum(1 for term in query_terms if term in haystack)
    return min(0.2, matches / max(1, len(query_terms)) * 0.2)


def _normalize_result_granularity(value: Any) -> str:
    normalized = str(value or "chunk").strip()
    return normalized if normalized in ALLOWED_RESULT_GRANULARITIES else "chunk"


def _ranking_strategy_for_intent(intent: str) -> str:
    if intent == "media_library_search":
        return "semantic_plus_bounded_lexical"
    if intent == "internal_links":
        return "semantic_plus_bounded_lexical_topic_anchor"
    if intent == "related_content":
        return "semantic_plus_bounded_title_topic"
    return "semantic"


def _embedding_space_readiness(
    *,
    indexed_embedding_models: list[str],
    query_embedding_model: str,
    requires_semantic_embedding: bool = False,
) -> dict[str, object]:
    indexed_models = sorted(
        {str(model).strip() for model in indexed_embedding_models if str(model).strip()}
    )
    query_model = str(query_embedding_model or "").strip()
    if requires_semantic_embedding and query_model.startswith("deterministic:"):
        return {
            "status": "semantic_embedding_required",
            "query_embedding_model": query_model,
            "indexed_embedding_models": indexed_models,
            "action": "configure_semantic_embedding_and_rebuild_index",
        }
    if any(model != query_model for model in indexed_models):
        return {
            "status": "embedding_space_mismatch",
            "query_embedding_model": query_model,
            "indexed_embedding_models": indexed_models,
            "action": "rebuild_index_with_current_embedding_model",
        }
    return {
        "status": "ready" if indexed_models else "empty_index",
        "query_embedding_model": query_model,
        "indexed_embedding_models": indexed_models,
        "action": "none" if indexed_models else "index_public_content",
    }


def _collapse_search_results_by_document(
    results: list[dict[str, object]],
) -> tuple[list[dict[str, object]], int]:
    documents: list[dict[str, object]] = []
    document_indexes: dict[str, int] = {}
    matched_chunk_keys: dict[str, set[tuple[str, int, int]]] = {}

    for result in results:
        source_type = str(result.get("source_type") or result.get("post_type") or "post")
        post_id = _coerce_int(result.get("post_id"), default=0)
        source_id = _coerce_int(result.get("source_id"), default=post_id)
        document_id = source_id if source_type == "comment" else post_id
        document_key = f"{source_type}:{document_id}"
        chunk_index = _coerce_int(result.get("chunk_index"), default=0)
        chunk_ref = {
            "source_type": source_type,
            "source_id": source_id,
            "chunk_index": chunk_index,
            "score": _coerce_float(result.get("score"), default=0.0),
        }
        chunk_key = (source_type, source_id, chunk_index)

        if document_key not in document_indexes:
            document = dict(result)
            document["document_key"] = document_key
            document["matched_chunks"] = [chunk_ref]
            document["matched_chunk_count"] = 1
            document_indexes[document_key] = len(documents)
            matched_chunk_keys[document_key] = {chunk_key}
            documents.append(document)
            continue

        if chunk_key in matched_chunk_keys[document_key]:
            continue
        matched_chunk_keys[document_key].add(chunk_key)
        document = documents[document_indexes[document_key]]
        matched_chunks = document.get("matched_chunks")
        if isinstance(matched_chunks, list):
            matched_chunks.append(chunk_ref)
            document["matched_chunk_count"] = len(matched_chunks)

    return documents, max(0, len(results) - len(documents))


def _article_terms(query: str) -> list[tuple[str, str]]:
    phrase = query.strip()
    han = r"[\u4e00-\u9fff]"
    latin = r"[a-zA-Z0-9]"
    if not 4 <= len(phrase) <= 32:
        return []
    # Split on script boundaries, never inside a product name.
    for first, last in ((latin, han), (han, latin)):
        match = re.fullmatch(rf"({first}{{2,}})\s*({last}{{2,}})", phrase)
        if match:
            return [(match[1].lower(), match[2].lower())]
    if not re.fullmatch(han + r"{4,16}", phrase):
        return []
    return [
        (phrase[:i], phrase[i + gap :])
        for gap in (0, 1)
        for i in range(2, len(phrase) - gap - 1)
        if not gap or phrase[i] == "的"
    ]


def _article_candidates(
    query: str, ranked: list[dict[str, object]], documents: list[dict[str, object]], stop: int
) -> list[dict[str, object]]:
    """Use eligible chunks, including those hidden by document collapse, for one slot."""
    pairs = _article_terms(query)
    if not pairs:
        return documents
    # Word boundaries for Latin tokens without excluding adjacent Han characters.
    def term(value: str) -> str:
        return rf"(?<![a-z0-9]){value}(?![a-z0-9])" if value.isascii() else value

    patterns = [
        re.compile(term(left) + r".{0,96}?" + term(right), re.I | re.S | re.ASCII)
        for left, right in pairs
    ]
    # Prefer titles, then the closest ordered pair. Vector order breaks ties.
    hits: dict[object, tuple[int, str]] = {}
    for row in ranked:
        post_id = row["post_id"]
        title = str(row.get("title") or "")
        if any(pattern.search(title) for pattern in patterns):
            hits[post_id] = (-1, "")
            continue
        chunk = str(row.get("chunk") or "")
        lower = chunk.lower()
        if not any(left in lower and right in lower for left, right in pairs):
            continue
        # Mask before taking a window so its edges cannot bisect a URL or email.
        clean = mask_article_text(chunk)
        for pattern in patterns:
            for match in pattern.finditer(clean):
                width = match.end() - match.start()
                if post_id not in hits or width < hits[post_id][0]:
                    hits[post_id] = (width, _match_context(clean, match.start(), width))
    if not hits:
        return documents
    result = documents.copy()
    best = min(hits, key=lambda key: hits[key][0])
    for index, row in enumerate(documents):
        post_id = row["post_id"]
        if index >= stop and post_id != best:
            continue
        if row.get("exact_query_match") or post_id not in hits:
            continue
        context = hits[post_id][1]
        if context:
            result[index] = dict(row, match_context=context)
        if post_id == best and index >= stop:
            result.insert(stop - 1, result.pop(index))
            break
    return result


def _query_match_info(query: str, chunk_text: str) -> dict[str, object]:
    normalized_query = " ".join(str(query or "").split())
    text = str(chunk_text or "")
    if not normalized_query or not text:
        return {
            "match_type": "semantic",
            "exact_query_match": False,
            "match_count": 0,
            "match_context": text[:360],
        }

    text_lower = text.lower()
    query_lower = normalized_query.lower()
    positions = _substring_positions(text_lower, query_lower)
    if positions:
        return {
            "match_type": "exact",
            "exact_query_match": True,
            "match_count": len(positions),
            "match_context": _match_context(text, positions[0], len(normalized_query)),
        }

    return {
        "match_type": "semantic",
        "exact_query_match": False,
        "match_count": 0,
        "match_context": text[:360],
    }


def _rank_search_results_for_query(
    query: str,
    results: list[dict[str, object]],
) -> list[dict[str, object]]:
    if not query.strip():
        return results
    return sorted(
        results,
        key=lambda result: (
            0 if bool(result.get("exact_query_match")) else 1,
            -_coerce_int(result.get("match_count"), default=0),
            -_coerce_float(result.get("score"), default=0.0),
            _coerce_int(result.get("post_id"), default=0),
        ),
    )


def _chunks_include_limit_truncation(chunks: list[dict[str, object]]) -> bool:
    for chunk in chunks:
        metadata = chunk.get("metadata")
        if isinstance(metadata, dict) and bool(metadata.get("chunk_limit_truncated")):
            return True
    return False


def _substring_positions(text: str, needle: str) -> list[int]:
    if not text or not needle:
        return []
    positions: list[int] = []
    start = 0
    while True:
        index = text.find(needle, start)
        if index < 0:
            return positions
        positions.append(index)
        start = index + max(1, len(needle))


def _match_context(text: str, position: int, match_length: int) -> str:
    start = max(0, position - 140)
    end = min(len(text), position + match_length + 180)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


def _reason_for_intent(intent: str) -> str:
    if intent == "site_search":
        return "The indexed passage may answer a site-content question with source context."
    if intent == "faq_candidates":
        return (
            "The indexed passage may reveal a repeated question or answerable site FAQ candidate."
        )
    if intent == "related_content":
        return "The indexed passage is related and may support topic cluster planning."
    if intent == "content_gap_analysis":
        return (
            "The indexed passage is related evidence for deciding whether coverage "
            "is missing or shallow."
        )
    if intent == "duplicate_check":
        return (
            "The indexed passage is similar enough to review before creating or "
            "publishing new content."
        )
    if intent == "internal_links":
        return "The indexed passage is semantically related and may support an internal link."
    if intent == "refresh_suggestions":
        return "The indexed passage is related to the requested refresh context."
    if intent == "writing_context":
        return "The indexed passage can provide site-specific writing context."
    if intent == "writing_support_plan":
        return (
            "The indexed passage can reduce writing preparation work without "
            "becoming an article draft."
        )
    if intent == "image_context":
        return "The indexed passage can inform image context or media planning."
    if intent == "media_library_search":
        return "The indexed visual evidence matches the requested media-library scene."
    return "Topic and intent are closely related."


def _suggested_use_for_intent(intent: str) -> str:
    return {
        "site_search": "answer_source",
        "internal_links": "internal_link",
        "related_content": "topic_cluster_candidate",
        "refresh_suggestions": "refresh_candidate",
        "faq_candidates": "faq_candidate",
        "content_gap_analysis": "gap_evidence",
        "duplicate_check": "duplicate_or_conflict_candidate",
        "writing_support_plan": "writing_support_evidence",
        "media_library_search": "media_library_candidate",
    }.get(intent, "reference_snippet")


def _serialize_vector_hit(
    hit: VectorSearchHit,
    *,
    intent: str,
    query: str = "",
    source_passages: list[str] | None = None,
) -> dict[str, object]:
    return _serialize_search_result(
        post_id=hit.post_id,
        source_type=hit.source_type,
        source_id=hit.source_id,
        parent_post_id=hit.parent_post_id,
        chunk_index=hit.chunk_index,
        title=hit.title,
        url=hit.url,
        chunk_text=hit.chunk_text,
        score=hit.score,
        intent=intent,
        query=query,
        source_passages=source_passages,
    )


def _serialize_search_result(
    *,
    post_id: int,
    source_type: str,
    source_id: int,
    parent_post_id: int,
    chunk_index: int,
    title: str,
    url: str,
    chunk_text: str,
    score: float,
    intent: str,
    query: str = "",
    source_passages: list[str] | None = None,
) -> dict[str, object]:
    match = _query_match_info(query, chunk_text)
    result: dict[str, object] = {
        "post_id": post_id,
        "source_type": source_type,
        "source_id": source_id,
        "parent_post_id": parent_post_id,
        "chunk_index": chunk_index,
        "title": title,
        "url": url,
        "chunk": chunk_text[:1200],
        "score": round(score, 4),
        "match_type": match["match_type"],
        "exact_query_match": match["exact_query_match"],
        "match_count": match["match_count"],
        "match_context": match["match_context"],
        "reason": _reason_for_intent(intent),
        "suggested_use": _suggested_use_for_intent(intent),
    }
    if intent == "internal_links":
        anchor_evidence = _source_anchor_evidence(
            source_passages or [],
            title=title,
            chunk_text=chunk_text,
        )
        result.update(
            {
                "anchor_text_candidates": _anchor_text_candidates(title, chunk_text),
                "link_target": {
                    "post_id": post_id,
                    "title": title,
                    "url": url,
                },
                "suggested_action": "insert_internal_link_after_editor_confirmation",
                "insert_mode": "wordpress_local_only",
            }
        )
        if anchor_evidence:
            result["anchor_or_context"] = anchor_evidence["anchor_or_context"]
            result["anchor_evidence"] = anchor_evidence
    elif intent == "writing_context":
        result.update(
            {
                "context_role": "site_reference",
                "citation": {
                    "post_id": post_id,
                    "title": title,
                    "url": url,
                },
                "usage_guidance": (
                    "Use as background context for generation; do not copy or publish "
                    "without WordPress-side editor approval."
                ),
            }
        )
    elif intent == "refresh_suggestions":
        result.update(
            {
                "refresh_action": "review_for_update_or_merge",
                "refresh_signals": ["topic_overlap", "semantic_similarity"],
                "suggested_action": "open_wordpress_editor_review",
                "update_mode": "wordpress_local_only",
            }
        )
    elif intent == "site_search":
        result.update(
            {
                "answer_source": {
                    "post_id": post_id,
                    "title": title,
                    "url": url,
                },
                "copilot_action": "answer_with_site_citation",
                "response_mode": "source_grounded_suggestion",
            }
        )
    elif intent == "faq_candidates":
        result.update(
            {
                "faq_candidate": {
                    "question_seed": _faq_question_seed(chunk_text),
                    "answer_source": {
                        "post_id": post_id,
                        "source_type": source_type,
                        "source_id": source_id,
                        "title": title,
                        "url": url,
                    },
                    "source_signal": "public_content_question",
                },
                "suggested_action": "review_or_add_faq_after_editor_confirmation",
                "faq_mode": "wordpress_local_only",
            }
        )
    elif intent == "related_content":
        result.update(
            {
                "cluster_candidate": {
                    "post_id": post_id,
                    "title": title,
                    "url": url,
                },
                "cluster_role": _cluster_role_for_score(score),
                "planning_action": "review_for_topic_cluster_or_hub_page",
                "planning_mode": "wordpress_local_only",
            }
        )
    elif intent == "content_gap_analysis":
        result.update(
            {
                "gap_signal": {
                    "coverage": _coverage_signal_for_score(score),
                    "evidence_source": {
                        "post_id": post_id,
                        "source_type": source_type,
                        "source_id": source_id,
                        "title": title,
                        "url": url,
                    },
                    "signals": ["semantic_near_match", "coverage_review_needed"],
                },
                "suggested_action": "review_for_new_or_expanded_content",
                "planning_mode": "wordpress_local_only",
            }
        )
    elif intent == "writing_support_plan":
        result.update(
            {
                "writing_support": {
                    "source_role": _writing_support_source_role(score),
                    "evidence_source": {
                        "post_id": post_id,
                        "source_type": source_type,
                        "source_id": source_id,
                        "title": title,
                        "url": url,
                    },
                    "pre_draft_tasks": [
                        "verify_facts_against_source",
                        "decide_expand_existing_or_write_new_coverage",
                        "collect_internal_link_and_media_candidates",
                    ],
                    "writer_next_action": "use_as_preparation_material_before_drafting",
                    "blocked_outputs": [
                        "article_body",
                        "article_title",
                        "seo_copy",
                        "article_write_plan",
                        "full_article_draft",
                        "ready_to_publish_content",
                        "auto_publish_instruction",
                        "direct_wordpress_write",
                    ],
                },
                "planning_mode": "wordpress_local_only",
            }
        )
    if intent in {"refresh_suggestions", "duplicate_check"}:
        result["duplicate_check"] = {
            "risk": _duplicate_risk_for_score(score),
            "signals": ["semantic_similarity", "topic_overlap"],
            "preflight_action": "review_existing_content_before_drafting",
            "conflict_action": "do_not_publish_until_wordpress_editor_review",
            "review_mode": "wordpress_local_only",
        }
    return result


def _workflow_support_for_intent(intent: str) -> dict[str, object]:
    if intent == "site_search":
        return {
            "workflow": "site_content_copilot",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "answer_sources",
        }
    if intent == "faq_candidates":
        return {
            "workflow": "faq_candidate_mining",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "faq_candidates",
        }
    if intent == "related_content":
        return {
            "workflow": "topic_cluster_planning",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "cluster_candidates",
        }
    if intent == "content_gap_analysis":
        return {
            "workflow": "content_gap_analysis",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "gap_evidence",
        }
    if intent == "duplicate_check":
        return {
            "workflow": "publish_preflight_duplicate_check",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "duplicate_or_conflict_candidates",
        }
    if intent == "internal_links":
        return {
            "workflow": "internal_link_recommendation",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "candidate_links",
        }
    if intent == "writing_context":
        return {
            "workflow": "writer_context_enrichment",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "reference_context",
        }
    if intent == "writing_support_plan":
        return {
            "workflow": "writer_preparation_support",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "pre_draft_support_plan",
            "writing_assistance_owner": "wordpress_local_writer",
        }
    if intent == "refresh_suggestions":
        return {
            "workflow": "content_refresh_review",
            "wordpress_write_owner": "wordpress_local",
            "cloud_output": "refresh_candidates",
        }
    return {
        "workflow": "site_knowledge_search",
        "wordpress_write_owner": "wordpress_local",
        "cloud_output": "search_results",
    }


PROPOSAL_HANDOFF_INTENTS = frozenset(
    {
        "content_gap_analysis",
        "duplicate_check",
        "faq_candidates",
        "internal_links",
        "refresh_suggestions",
        "related_content",
        "writing_support_plan",
    }
)


def _agent_handoff_for_search(
    *,
    intent: str,
    workflow_support: dict[str, object],
    evidence_gate: dict[str, object],
    results: list[dict[str, object]],
) -> dict[str, object]:
    handoff_type = "proposal_input" if intent in PROPOSAL_HANDOFF_INTENTS else "suggestion_only"
    evidence_refs = _agent_evidence_refs(results)
    proposal_input: dict[str, object] = {}
    if handoff_type == "proposal_input":
        proposal_input = {
            "source": "site_knowledge",
            "intent": intent,
            "workflow": str(workflow_support.get("workflow") or "site_knowledge_search"),
            "cloud_output": str(workflow_support.get("cloud_output") or "search_results"),
            "local_next_action": _agent_local_next_action_for_intent(intent),
            "evidence_refs": evidence_refs,
            "blocked_outputs": [
                "direct_wordpress_write",
                "cloud_publish",
                "article_body",
                "article_title",
                "seo_copy",
                "article_write_plan",
                "full_article_draft",
                "ready_to_publish_content",
                "auto_publish_instruction",
            ],
        }

    agent_metadata = get_agent_handoff_metadata(SITE_KNOWLEDGE_SUGGESTION_AGENT_ID)
    return {
        "agent_id": str(agent_metadata.get("agent_id") or SITE_KNOWLEDGE_SUGGESTION_AGENT_ID),
        "agent_version": str(agent_metadata.get("agent_version") or ""),
        "agent_role": str(agent_metadata.get("agent_role") or ""),
        "triggering_ability": SITE_KNOWLEDGE_SEARCH_ABILITY,
        "triggering_contract": SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_SEARCH_ABILITY],
        "handoff_type": handoff_type,
        "handoff_owner": str(agent_metadata.get("handoff_owner") or "wordpress_local"),
        "local_handoff_owner": "wordpress_local",
        "requires_local_approval": handoff_type == "proposal_input",
        "write_posture": "suggestion_only",
        "direct_wordpress_write": bool(agent_metadata.get("direct_wordpress_write")),
        "execution_pattern": str(agent_metadata.get("execution_pattern") or "inline"),
        "storage_mode": str(agent_metadata.get("storage_mode") or "result_only"),
        "workflow": str(workflow_support.get("workflow") or "site_knowledge_search"),
        "cloud_output": str(workflow_support.get("cloud_output") or "search_results"),
        "evidence_gate_status": str(evidence_gate.get("status") or "insufficient_evidence"),
        "evidence_count": len(evidence_refs),
        "evidence_requirements": {
            "min_score": evidence_gate.get("min_score", 0),
            "required_sources": evidence_gate.get("required_sources", 1),
            "no_hit_policy": str(evidence_gate.get("no_hit_policy") or "abstain"),
        },
        "allowed_actions": _string_list(agent_metadata.get("allowed_actions")),
        "stop_conditions": _string_list(agent_metadata.get("stop_conditions")),
        "forbidden_actions": _string_list(agent_metadata.get("forbidden_actions")),
        "fail_closed_behavior": str(agent_metadata.get("fail_closed_behavior") or ""),
        "proposal_input": proposal_input,
    }


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _agent_evidence_refs(results: list[dict[str, object]]) -> list[dict[str, object]]:
    evidence_refs: list[dict[str, object]] = []
    for item in results[:5]:
        evidence_refs.append(
            {
                "post_id": _coerce_int(item.get("post_id"), default=0),
                "source_type": str(item.get("source_type") or ""),
                "source_id": _coerce_int(item.get("source_id"), default=0),
                "title": str(item.get("title") or ""),
                "url": str(item.get("url") or ""),
                "score": item.get("score") if isinstance(item.get("score"), float) else 0,
                "suggested_use": str(item.get("suggested_use") or ""),
            }
        )
    return evidence_refs


def _agent_local_next_action_for_intent(intent: str) -> str:
    if intent == "content_gap_analysis":
        return "review_content_gap_before_local_plan"
    if intent == "duplicate_check":
        return "review_duplicate_risk_before_drafting"
    if intent == "faq_candidates":
        return "review_faq_candidate_before_local_proposal"
    if intent == "internal_links":
        return "create_internal_link_proposal_after_editor_review"
    if intent == "refresh_suggestions":
        return "review_refresh_candidate_before_local_update"
    if intent == "related_content":
        return "review_topic_cluster_candidate"
    if intent == "writing_support_plan":
        return "use_pre_draft_support_in_local_writer_workflow"
    return "display_suggestion_with_evidence"


def _anchor_text_candidates(title: str, chunk_text: str) -> list[str]:
    candidates = []
    normalized_title = " ".join(str(title or "").split())
    if normalized_title:
        candidates.append(normalized_title[:80])

    words = [word.strip(".,;:!?()[]{}\"'") for word in str(chunk_text or "").split()]
    words = [word for word in words if len(word) >= 2]
    if len(words) >= 4:
        phrase = " ".join(words[: min(8, len(words))])
        if phrase and phrase not in candidates:
            candidates.append(phrase[:80])
    return candidates[:3]


def _attach_source_anchor_evidence(
    results: list[dict[str, object]],
    *,
    intent: str,
    source_passages: list[str],
) -> list[dict[str, object]]:
    if intent != "internal_links" or not source_passages:
        return results
    source_passages = [source_prose_for_anchor(passage) for passage in source_passages]
    source_prefixes = _anchor_source_prefixes(source_passages)
    projected: list[dict[str, object]] = []
    for item in results:
        result = dict(item)
        result.pop("anchor_evidence", None)
        result.pop("anchor_or_context", None)
        anchor_evidence = _source_anchor_evidence(
            source_passages,
            title=str(result.get("title") or ""),
            chunk_text=str(result.get("chunk") or ""),
            source_prefixes=source_prefixes,
        )
        if anchor_evidence:
            result["anchor_or_context"] = anchor_evidence["anchor_or_context"]
            result["anchor_evidence"] = anchor_evidence
        projected.append(result)
    return projected


def _source_anchor_evidence(
    source_passages: list[str],
    *,
    title: str,
    chunk_text: str,
    source_prefixes: dict[str, set[int]] | None = None,
) -> dict[str, object]:
    if source_prefixes is None:
        source_passages = [source_prose_for_anchor(passage) for passage in source_passages]
    # A short uppercase identifier explicitly leading a descriptive title can
    # be more useful than a longer shared platform name. This remains literal
    # evidence, not a claim that two documents describe the same resource.
    subject = re.match(r"^([A-Z][A-Z0-9]{3,4})\s+[–—-]\s+\S", title.strip())
    if subject and subject[1].lower() not in (
        GENERIC_INTERNAL_LINK_ANCHORS | {"demo", "docs", "code", "guide", "theme"}
    ):
        pattern = re.compile(
            r"(?<![A-Za-z0-9_])" + re.escape(subject[1]) + r"(?![A-Za-z0-9_])",
            re.IGNORECASE | re.ASCII,
        )
        for passage_index, passage in enumerate(source_passages):
            match = pattern.search(passage)
            if match:
                return {
                    "anchor_or_context": match[0],
                    "basis": "exact_source_target_phrase",
                    "source_passage_index": passage_index,
                    "target_field": "title",
                    "exact_source_passage_match": True,
                }
    candidates: list[tuple[int, int, int, str, str]] = []
    normalized_title = _normalize_anchor_comparison(title)
    if source_prefixes is None:
        source_prefixes = _anchor_source_prefixes(source_passages)
    for target_priority, target_field, target_text in (
        (2, "title", title),
        (1, "chunk", chunk_text),
    ):
        target = " ".join(str(target_text or "").split())
        if not target:
            continue
        target_starts = _anchor_target_starts(target, source_prefixes)
        for passage_index, passage in enumerate(source_passages):
            for phrase in _exact_shared_anchor_phrases(
                passage, target, target_starts=target_starts.get(passage_index, [])
            ):
                normalized_phrase = _normalize_anchor_comparison(phrase)
                if not _is_specific_anchor_phrase(phrase) or normalized_phrase == normalized_title:
                    continue
                candidates.append(
                    (
                        target_priority,
                        len(normalized_phrase),
                        -passage_index,
                        phrase,
                        target_field,
                    )
                )
        # Every title candidate outranks every chunk candidate. Preserve the
        # existing tie-breaks across passages without scanning a losing field.
        if candidates:
            break

    if not candidates:
        return {}
    _, _, negative_passage_index, phrase, target_field = max(candidates)
    return {
        "anchor_or_context": phrase,
        "basis": "exact_source_target_phrase",
        "source_passage_index": -negative_passage_index,
        "target_field": target_field,
        "exact_source_passage_match": True,
    }


def _anchor_source_prefixes(source_passages: list[str]) -> dict[str, set[int]]:
    prefixes: dict[str, set[int]] = {}
    for passage_index, source in enumerate(source_passages):
        folded = source.casefold()
        for start in range(len(folded) - 3):
            prefixes.setdefault(folded[start : start + 4], set()).add(passage_index)
    return prefixes


def _anchor_target_starts(
    target: str, source_prefixes: dict[str, set[int]]
) -> dict[int, list[int]]:
    # Any accepted phrase has at least four characters. A missing folded
    # prefix rules it out, while exact matching and word boundaries below
    # remain authoritative. Casefold is only a conservative prefilter.
    starts: dict[int, list[int]] = {}
    possible_passages: set[int] = set()
    for start in range(len(target) - 1, -1, -1):
        if target[start] not in " \t\n\r,.;:!?，。；：！？、()[]{}<>\"'":
            possible_passages = (
                source_prefixes.get(target[start : start + 4].casefold()[:4], set())
                if start + 4 <= len(target)
                else set()
            )
        for passage_index in possible_passages:
            starts.setdefault(passage_index, []).append(start)
    for passage_starts in starts.values():
        passage_starts.reverse()
    return starts


def _exact_shared_anchor_phrases(
    source: str, target: str, *, target_starts: list[int] | None = None
) -> list[str]:
    phrases: list[str] = []
    source_lower = source.lower()
    if target_starts is None:
        target_starts = _anchor_target_starts(target, _anchor_source_prefixes([source])).get(0, [])
    if not target_starts:
        return []
    for size in range(min(48, len(target)), 3, -1):
        seen: set[str] = set()
        for start in target_starts:
            if start + size > len(target):
                break
            raw = target[start : start + size]
            phrase = raw.strip(" \t\n\r,.;:!?，。；：！？、()[]{}<>\"'")
            if len(phrase) < 4 or phrase in seen:
                continue
            # Most target windows do not occur in the source. Reject those with
            # a cheap substring lookup before checking ASCII word boundaries.
            if phrase.lower() not in source_lower:
                continue
            phrase_start = start + raw.find(phrase)
            if _splits_ascii_word(target, phrase_start, len(phrase)):
                continue
            seen.add(phrase)
            offset = _exact_anchor_offset(source_lower, phrase.lower())
            if offset < 0:
                continue
            exact = source[offset : offset + len(phrase)]
            if _is_specific_anchor_phrase(exact):
                phrases.append(exact)
        if phrases:
            break
    return phrases


def _exact_anchor_offset(source: str, phrase: str) -> int:
    offset = source.find(phrase)
    while offset >= 0:
        if not _splits_ascii_word(source, offset, len(phrase)):
            return offset
        offset = source.find(phrase, offset + 1)
    return -1


def _splits_ascii_word(text: str, start: int, length: int) -> bool:
    end = start + length
    starts_inside_word = (
        start > 0
        and bool(re.match(r"[A-Za-z0-9_]", text[start : start + 1]))
        and bool(re.match(r"[A-Za-z0-9_]", text[start - 1 : start]))
    )
    ends_inside_word = (
        end < len(text)
        and bool(re.match(r"[A-Za-z0-9_]", text[end - 1 : end]))
        and bool(re.match(r"[A-Za-z0-9_]", text[end : end + 1]))
    )
    return starts_inside_word or ends_inside_word


def _normalize_anchor_comparison(value: str) -> str:
    return re.sub(r"[^\w\u3400-\u9fff]+", "", str(value or "").lower(), flags=re.UNICODE)


def _is_specific_anchor_phrase(value: str) -> bool:
    phrase = " ".join(str(value or "").split()).strip()
    normalized = _normalize_anchor_comparison(phrase)
    if not 4 <= len(normalized) <= 48:
        return False
    if normalized in GENERIC_INTERNAL_LINK_ANCHORS:
        return False
    if re.search(r"[。！？!?；;\n\r]", phrase):
        return False
    ascii_words = re.findall(r"[A-Za-z0-9]+", phrase)
    has_cjk = bool(re.search(r"[\u3400-\u9fff]", phrase))
    if not has_cjk and len(ascii_words) < 2 and len(normalized) < 6:
        return False
    return True


def _duplicate_risk_for_score(score: float) -> str:
    if score >= 0.85:
        return "high"
    if score >= 0.7:
        return "medium"
    return "low"


def _coverage_signal_for_score(score: float) -> str:
    if score >= 0.85:
        return "covered_or_duplicate_risk"
    if score >= 0.65:
        return "partially_covered"
    return "possible_gap"


def _faq_question_seed(chunk_text: str) -> str:
    text = " ".join(str(chunk_text or "").split())
    if not text:
        return ""
    for marker in ("?", "？"):
        if marker in text:
            return text.split(marker, 1)[0][:180] + marker
    return text[:180]


def _cluster_role_for_score(score: float) -> str:
    if score >= 0.85:
        return "hub_or_core_reference"
    if score >= 0.7:
        return "supporting_reference"
    return "loose_related_reference"


def _writing_support_source_role(score: float) -> str:
    if score >= 0.85:
        return "primary_existing_coverage"
    if score >= 0.7:
        return "supporting_context"
    return "background_or_gap_signal"
