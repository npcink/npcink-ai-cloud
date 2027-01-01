"""Cloud-authorized site media. A signed change is not a service grant."""

from __future__ import annotations

import base64
import json
import logging
import math
import re
from hashlib import sha256
from io import BytesIO
from time import monotonic_ns, perf_counter
from typing import Any
from uuid import uuid4

from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.registry import (
    build_provider_adapter_from_connection,
    execution_connections_by_provider,
)
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.providers.siliconflow import MediaEmbeddingUsage, SiliconFlowProviderAdapter
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import ProviderConnection, RunRecord, ServiceSetting, Site, SiteKnowledgeChunk
from app.domain.media_artifacts.input_loading import load_artifact_input
from app.domain.media_artifacts.store import ArtifactStore
from app.domain.runtime.data_guard import find_runtime_data_guard_finding
from app.domain.runtime.errors import RuntimeErrorBase, RuntimeExecutionContractError
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.provider_execution import (
    ProviderCallEvidenceCommand,
    RuntimeProviderExecutionService,
)
from app.domain.site_knowledge import media_projection
from app.domain.site_knowledge.article_embedding import (
    account_revision,
    dispatch_pin,
    is_source_binding,
    matches_source,
)
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_CONTRACTS,
    SITE_KNOWLEDGE_PROFILE_ID,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)
from app.domain.site_knowledge.index_budget import INDEX_INTENT
from app.domain.site_knowledge.repository import SiteKnowledgeRepository
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_BASE_URL,
    VL_DIMENSIONS,
    VL_MODEL,
    VL_SPACE_ID,
)

MEDIA = "native_media_pixels.v1"
logger = logging.getLogger(__name__)

def _log_media_search_timing(
    settings: Settings,
    *,
    run_id: str,
    embedding_ms: float,
    retrieval_ms: float,
    total_ms: float,
) -> None:
    # Development/test diagnostics only. Never emit this internal timing from production.
    if settings.environment not in {"development", "test"}:
        return
    logger.info(
        "native media search timing run_id=%s surface=%s intent=%s "
        "embedding_ms=%s retrieval_ms=%s total_ms=%s",
        run_id,
        SURFACE,
        "media_library_search",
        embedding_ms,
        retrieval_ms,
        total_ms,
        extra={"run_id": run_id, "site_knowledge_timing": True},
    )

PREFIX = "Instruct: Retrieve an image that matches the following description.\nQuery: "


def _require(ok: object) -> None:
    if not ok:
        raise ProviderExecutionError(
            "provider.invalid_request", "Media grant or input unavailable", retryable=False
        )


def _thumbnail(data: bytes) -> str:
    _require(type(data) is bytes and 0 < len(data) <= 1024 * 1024)
    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            _require(max(image.size) <= 768)
            output = BytesIO()
            with ImageOps.exif_transpose(image) as oriented:
                with oriented.convert("RGB") as rgb:
                    rgb.save(output, "JPEG", quality=85)
            return base64.b64encode(output.getvalue()).decode("ascii")
    except (ValueError, OSError, Image.DecompressionBombError):
        raise ProviderExecutionError(
            "provider.invalid_request", "Invalid media thumbnail", retryable=False
        ) from None


def media_index_id(site_id: str) -> str:
    return "media_" + sha256(site_id.encode()).hexdigest()[:56]


NEW_MEDIA_POLICY = "new_wordpress_media_delivery"


def _media_policy(session: Session, deployment: str = "production") -> dict[str, Any] | None:
    row = session.get(ServiceSetting, NEW_MEDIA_POLICY, populate_existing=True)
    if not (row and row.setting_kind == NEW_MEDIA_POLICY and row.enabled
            and row.status == "ready" and isinstance(row.config_json, dict)):
        return None
    cfg = row.config_json
    if not (deployment in ("production", "development") and cfg.get("deployment") == deployment
            and cfg.get("incremental") is True
            and cfg.get("retrieval") == "milvus"
            and cfg.get("probe") == "vl8b-pixels-4096.v1"
            and all(isinstance(cfg.get(k), str) and cfg[k].strip()
                    for k in ("account_revision", "revision"))
            and all(type(cfg.get(k)) in (int, float) and 0 < cfg[k] <= 1e9
                    for k in ("query_price", "image_price"))):
        return None
    return cfg


def bind_new_media_index(session: Session, site: Site, *, deployment: str = "production") -> None:
    """New Addon exchanges only. No inherited text grant or client-selected provider."""
    cfg = _media_policy(session, deployment)
    index = media_index_id(site.site_id)
    if (not cfg or not site.account_id or site.status != "active"
            or session.get(ServiceSetting, index) is not None
            or session.get(Site, index) is not None):
        return
    providers = execution_connections_by_provider(
        session.scalars(select(ProviderConnection).where(ProviderConnection.enabled.is_(True)))
    ).get("siliconflow", [])
    if (len(providers) != 1 or not _ready_provider(providers[0])
            or not matches_source(providers[0], cfg["account_revision"])):
        return
    session.add(Site(site_id=index, account_id=site.account_id, name="Media index",
                     metadata_json={"media_source_site": site.site_id}))
    session.add(ServiceSetting(
        setting_id=index, setting_kind=MEDIA, enabled=True, status="ready",
        config_json=dict(policy=NEW_MEDIA_POLICY, deployment=deployment, items={},
                         generation=_generation(), probe=cfg["probe"],
                         account_revision=cfg["account_revision"],
                         native_search=cfg.get("native_search") is True),
    ))
    session.flush()


def _ready_provider(row: ProviderConnection) -> bool:
    return bool(row.base_url == SITE_KNOWLEDGE_VECTOR_BASE_URL
                and row.source_role == "execution_source" and row.provider_type == "siliconflow"
                and row.status == "ready" and row.secret_ciphertext)


def managed_media(session: Session, site_id: str) -> bool:
    row = session.get(ServiceSetting, media_index_id(site_id))
    return bool(row and row.setting_kind == MEDIA and isinstance(row.config_json, dict)
                and row.config_json.get("policy") == NEW_MEDIA_POLICY)


def managed_binding(settings: Settings, cfg: dict[str, Any]) -> bool:
    """Only legacy host pins lack both keys. Never reinterpret a partial grant as a pin."""
    if "deployment" not in cfg and "policy" not in cfg:
        _require(settings.environment in {"test", "development"})
        return False
    _require(settings.environment in {"production", "development"}
             and cfg.get("deployment") == settings.environment
             and cfg.get("policy") == NEW_MEDIA_POLICY and "host_sync_v1" not in cfg)
    return True


def _deployed(session: Session, settings: Settings, cfg: dict[str, Any], action: str) -> bool:
    if not managed_binding(settings, cfg):
        return False
    if action == "withdraw":
        return True
    policy = _media_policy(session, settings.environment)
    _require(settings.site_knowledge_vector_backend == "zilliz_cloud"
             and policy
             and policy["account_revision"] == cfg.get("account_revision"))
    assert policy
    if action == "search":
        _require(cfg.get("native_search") is True and policy.get("native_search") is True)
    # Only the transient manifest participates in run pins, never the stored grant.
    if is_source_binding(policy["account_revision"]):
        row = _media_source(session)
        _require(matches_source(row, policy["account_revision"]))
        cfg.update(dispatch_pin(row, policy["account_revision"]))
    cfg.update({k: policy[k] for k in ("revision", "image_price", "query_price")})
    return True


def delivery_status(
    session: Session, settings: Settings, site_id: str, requested: list[int],
    page: tuple[int, int] | None,
) -> dict[str, Any] | None:
    if not managed_media(session, site_id):
        return None
    index = session.get(Site, media_index_id(site_id))
    site = session.get(Site, site_id)
    row = session.get(ServiceSetting, media_index_id(site_id))
    if not (index and site and site.account_id and index.account_id == site.account_id
            and index.status == site.status == "active"
            and index.metadata_json == {"media_source_site": site_id}
            and row and row.config_json and settings.environment in {"production", "development"}
            and row.config_json.get("deployment") == settings.environment
            and "host_sync_v1" not in row.config_json
            and settings.site_knowledge_vector_backend in {"postgres_json", "zilliz_cloud"}):
        raise RuntimeErrorBase(403, "site_knowledge.scope_invalid", "Invalid image binding")
    cfg = row.config_json
    items = cfg.get("items")
    if not _manifest_valid(items, cfg.get("generation"), allow_empty=True):
        raise RuntimeErrorBase(503, "site_knowledge.index_not_ready", "Invalid image generation")
    assert isinstance(items, dict)
    policy = _media_policy(session, settings.environment)
    enabled = bool(settings.site_knowledge_vector_backend == "zilliz_cloud"
                   and row.enabled and row.status == "ready" and policy
                   and policy["account_revision"] == cfg.get("account_revision")
                   and cfg.get("probe") == policy["probe"]
                   and not settings.commercial_emergency_stop)
    result: dict[str, Any] = dict(
        environment=settings.environment, site_id=site_id, generation=cfg["generation"],
        enabled=enabled,
        native_search=bool(enabled and policy and policy.get("native_search") is True
                           and cfg.get("native_search") is True),
    )
    if page:
        after, limit = page
        ids = sorted(int(k) for k in items if int(k) > after)
        result["after_source_id"] = after
        result["has_more"] = len(ids) > limit
        requested = ids[:limit]
        result["next_after_source_id"] = requested[-1] if result["has_more"] else 0
    if requested or page:
        try:
            published = media_projection.published_pixels(session, index, items, requested)
            ready = {i for i, _ in published}
        except ProviderExecutionError as exc:
            raise RuntimeErrorBase(503, "site_knowledge.index_not_ready", "Invalid image") from exc
        result["items"] = [dict(attachment_id=i, sha256=items.get(str(i)),
                                indexed=i in ready)
                           for i in requested]
    return result


def media_policy(config: dict[str, Any], digest: str, attachment_id: int) -> dict[str, Any]:
    key = str(attachment_id)
    if config.get("policy") == NEW_MEDIA_POLICY and config["items"].get(key) == digest:
        # An unrelated image may finish while this one is at the provider.
        frozen = image_recovery_proof(config, key, True)
    else:
        frozen = sha256(json.dumps(config, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return {
        MEDIA: {"digest": digest, "attachment_id": attachment_id, "grant": frozen},
        "allow_fallback": False,
        "retry_max": 0,
    }


def _index(session: Session, site_id: str) -> Site:
    begin_sqlite_write(session)  # SQLite ignores FOR UPDATE.
    source = session.get(Site, site_id, populate_existing=True)
    target = session.get(
        Site,
        media_index_id(site_id),
        with_for_update=True,
        populate_existing=True,
    )
    if not target or not source or not source.account_id or target.account_id != source.account_id:
        raise ProviderExecutionError(
            "provider.invalid_request", "Invalid media site", retryable=False
        )
    _require(
        source.status == target.status == "active"
        and target.metadata_json == {"media_source_site": site_id}
    )
    return target


def _manifest(session: Session, index: Site) -> dict[str, Any]:
    row = session.get(ServiceSetting, index.site_id, with_for_update=True, populate_existing=True)
    if not row or not row.enabled or row.status != "ready" or row.setting_kind != MEDIA:
        raise ProviderExecutionError("provider.invalid_request", "No media grant", retryable=False)
    config = row.config_json or {}
    _require(
        isinstance(config, dict) and "dispatch_revision" not in config
        and not ("host_sync_v1" in config and ("policy" in config or "deployment" in config))
        and config.get("probe") == "vl8b-pixels-4096.v1"
        and _manifest_valid(
            config.get("items"),
            config.get("generation"),
            allow_empty=(bool(config.get("host_sync_v1"))
                         or config.get("policy") == NEW_MEDIA_POLICY),
        )
    )
    return dict(config)


def _query_center(config: dict[str, Any]) -> list[float] | None:
    if "query_center_v1" not in config:
        return None
    profile = config["query_center_v1"]
    _require(
        isinstance(profile, dict)
        and profile.get("space") == VL_SPACE_ID
        and profile.get("prefix") == PREFIX
    )
    mean = profile.get("mean")
    _require(
        isinstance(mean, list)
        and len(mean) == VL_DIMENSIONS
        and all(type(x) in (float, int) and -1 <= x <= 1 for x in mean)
        and 0 < math.hypot(*mean) < 1
    )
    return mean


def _rank_media(scores: list[tuple[float, int]], adjusted: list[tuple[float, int]]) -> list[int]:
    raw = [i for _, i in sorted(scores, reverse=True)]
    if not adjusted:
        return raw[:10]
    # Keep both raw leaders in the ten when centering suppresses a screenshot.
    ranked = [i for _, i in sorted(adjusted, reverse=True)]
    selected = set(raw[:2])
    for i in ranked:
        if len(selected) == 10:
            break
        selected.add(i)
    return [i for i in ranked if i in selected]


MEDIA_INPUT_CAP = 32768


def image_attempt_key(cfg: dict[str, Any], key: str) -> str:
    epoch = cfg.get("host_epochs", {}).get(key, cfg["generation"])
    return sha256(f"{key}:{epoch}:{cfg['items'][key]}".encode()).hexdigest()


RECOVERY_PROOF = "native_image_recovery_v1"


def image_recovery_proof(cfg: dict[str, Any], key: str, incremental: bool) -> str:
    # Bind all configuration except manifest-wide churn. Revocation/regrant changes
    # the individual epoch even if the replacement JPEG is byte-identical.
    page_fields = {"generation", "previous_generation", "host_epochs", "items", "incremental_items"}
    stable = {k: v for k, v in cfg.items() if k not in page_fields}
    bound = [stable, image_attempt_key(cfg, key), incremental]
    return sha256(json.dumps(bound, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _claim_image(session: Session, index: Site, cfg: dict[str, Any], aid: int) -> None:
    # Under the index/grant lock. Keep attempts outside the signed policy and
    # commit with the budget claim. An uncertain dispatch must not be retried.
    grant = session.get(ServiceSetting, index.site_id)
    if grant is None:
        raise ProviderExecutionError("provider.invalid_request", "Missing grant", retryable=False)
    metadata = grant.metadata_json or {}
    keys = {k: image_attempt_key(cfg, k) for k in cfg["items"]}
    attempts = set(metadata.get("image_attempts_v1", [])) & set(keys.values())
    key = keys[str(aid)]
    _require(key not in attempts)
    grant.metadata_json = {**metadata, "image_attempts_v1": sorted(attempts | {key})}


def _media_source(session: Session) -> ProviderConnection:
    rows = session.scalars(select(ProviderConnection).where(
        ProviderConnection.enabled.is_(True)
    ).execution_options(populate_existing=True))
    providers = execution_connections_by_provider(rows).get("siliconflow", [])
    _require(len(providers) == 1 and _ready_provider(providers[0]))
    return providers[0]


def media_route(
    session: Session, settings: Settings, tariff: dict[str, Any], *, account: str, image: bool,
) -> tuple[ProviderConnection, SiliconFlowProviderAdapter, dict[str, Any]]:
    """Resolve the shared execution account and its fixed per-modality quote."""
    row = _media_source(session)
    _require(account_revision(row) == account)
    if "dispatch_revision" in tariff:
        _require(matches_source(row, tariff.get("account_revision")))
    adapter = build_provider_adapter_from_connection(settings, row)
    if (
        not isinstance(adapter, SiliconFlowProviderAdapter)
        or adapter.base_url != SITE_KNOWLEDGE_VECTOR_BASE_URL
        or not adapter.api_key
        or adapter.extra_headers
    ):
        raise ProviderExecutionError(
            "provider.invalid_request", "Invalid media route", retryable=False
        )
    quote = dict(
        model_id=VL_MODEL,
        unit="per_million_tokens_cny",
        source="operator_media_image" if image else "operator_media_query",
        revision=tariff.get("revision"),
        price_input=tariff.get("query_price"),
        max_input_tokens=MEDIA_INPUT_CAP,
        route=provider_connection_route(row).identity,
    )
    if image:
        quote["price_visual"] = tariff.get("image_price")
    return row, adapter, quote


def execute_media(
    settings: Settings,
    service: RuntimeProviderExecutionService,
    run_id: str,
    *,
    attachment_id: int = 0,
    jpeg: bytes = b"",
    query: str = "",
    media_limit: int | None = None,
    generation: str | None = None,
) -> list[int]:
    """One admitted run, at most one dispatch. Only return IDs for local WP revalidation."""
    started = perf_counter()
    _require(
        settings.environment in {"test", "development", "production"}
        and settings.site_knowledge_vector_backend in {"postgres_json", "zilliz_cloud"}
        and not settings.commercial_emergency_stop
    )
    _require(
        type(attachment_id) is int
        and attachment_id >= 0
        and type(query) is str
        and type(jpeg) is bytes
    )
    sync = attachment_id > 0
    _require(
        (not query and bool(jpeg))
        if sync
        else (not jpeg and bool(query.strip()) and len(query) <= 500)
    )
    digest = sha256(jpeg if sync else query.encode()).hexdigest()
    with get_session(settings.database_url) as session:
        run = session.get(RunRecord, run_id, with_for_update=True)
        if not run:
            raise ProviderExecutionError("provider.invalid_request", "Missing run", retryable=False)
        site_id = run.site_id
        index = _index(session, site_id)
        cfg = _manifest(session, index)
        _require(
            run.account_id == index.account_id
            and run.status == "running"
            and run.cancel_requested_at is None
            and run.ability_name
            == (SITE_KNOWLEDGE_SYNC_ABILITY if sync else SITE_KNOWLEDGE_SEARCH_ABILITY)
        )
        managed = _deployed(session, settings, cfg, "index" if sync else "search")
        center = None if sync else _query_center(cfg)
        policy = media_policy(cfg, digest, attachment_id)
        _require(_matches(run, policy))
        if managed and sync:
            _require(generation == cfg["generation"])
        replacement = None
        # Compare the old generation before replacing a digest or incurring a charge.
        projection = media_projection.ready(session, settings, index, cfg["items"])
        if managed and sync:
            key = str(attachment_id)
            if cfg["items"].get(key) != digest:
                # Only after loading this site's immutable artifact and matching its digest.
                # Commit the change and attempt together with the budget claim, never earlier.
                grant = session.get(ServiceSetting, index.site_id)
                assert grant and grant.config_json
                _require(key in cfg["items"] or len(cfg["items"]) <
                         settings.site_knowledge_max_indexed_documents_per_site)
                if key in cfg["items"]:
                    # The old SQL row disappears with the claim. A failed or interrupted
                    # replacement must not leave the old vector marked ready.
                    replacement = media_projection.mark_pending(grant, {attachment_id})
                updated = host_revision(grant.config_json, {**cfg["items"], key: digest})
                updated["incremental_items"] = sorted(updated["items"])
                grant.config_json = updated
                cfg.update(updated)
                policy = media_policy(cfg, digest, attachment_id)
                run.policy_json = {**(run.policy_json or {}), MEDIA: policy[MEDIA]}
                SiteKnowledgeRepository(session).delete_source_index(
                    site_id=index.site_id, source_type="media", source_id=attachment_id
                )
        _require(not sync or cfg["items"].get(str(attachment_id)) == digest)
        if managed:
            candidates = media_projection.published_pixels(
                session, index, cfg["items"], [attachment_id] if sync else None
            )
            try:
                published = next(candidates, None) is not None
            finally:
                candidates.close()
            if not sync and not published:
                return []
            if sync and published:
                return [attachment_id]
        if sync:
            repo = SiteKnowledgeRepository(session)
            if not managed and (
                repo.document_content_hash(
                    site_id=index.site_id, source_type="media", source_id=attachment_id
                )
                == digest
                and session.scalar(
                    select(SiteKnowledgeChunk.id).where(
                        SiteKnowledgeChunk.site_id == index.site_id,
                        SiteKnowledgeChunk.source_type == "media",
                        SiteKnowledgeChunk.source_id == attachment_id,
                        SiteKnowledgeChunk.chunk_index == 0,
                        SiteKnowledgeChunk.content_hash == digest,
                        SiteKnowledgeChunk.embedding_model == VL_SPACE_ID,
                    )
                )
                is not None
            ):
                return [attachment_id]
            _capacity(repo, index, attachment_id, media_limit, settings)
        pin = cfg.get("dispatch_revision", cfg.get("account_revision", ""))
        row, adapter, quote = media_route(
            session, settings, cfg, account=pin, image=sync,
        )
        if sync:
            payload: dict[str, str] | str = {"image": "data:image/jpeg;base64," + _thumbnail(jpeg)}
        else:
            # Only a calibrated mean requires the exact instruction used to build it.
            payload = PREFIX + query if center is not None else query
        if sync:
            _claim_image(session, index, cfg, attachment_id)
            if str(attachment_id) in cfg.get("incremental_items", []):
                run.policy_json = {**(run.policy_json or {}), INDEX_INTENT: "incremental"}
        guard = service.native_guard()
        settle = guard.claim_media_input(session, run, quote, digest)
        session.commit()
        start = monotonic_ns()
        error = None
        usage = None
        embedding_started = perf_counter()
        try:
            vector, usage = adapter.embed_media(payload)
        except ProviderExecutionError as exc:
            error = exc
            usage = exc.reported_usage
        embedding_ms = round((perf_counter() - embedding_started) * 1000, 1)
        with settle(usage) as proof:
            service.record_provider_call(
                repository=RuntimeRepository(session),
                run=run,
                native_settlement=proof,
                usage_context={
                    "prompt_tokens": usage.prompt_tokens,
                    "image_tokens": usage.image_tokens,
                    "text_cny_per_million": quote["price_input"],
                    "visual_cny_per_million": quote.get("price_visual"),
                    "media_price_revision": quote["revision"],
                }
                if isinstance(usage, MediaEmbeddingUsage)
                else None,
                command=ProviderCallEvidenceCommand(
                    "siliconflow",
                    VL_MODEL,
                    MEDIA,
                    "unspecified",
                    (monotonic_ns() - start) // 1000000,
                    usage.total_input_tokens if usage else 0,
                    0,
                    0,
                    0,
                    False,
                    error.error_code if error else None,
                ),
            )
        session.commit()
        if error:
            raise error
        session.refresh(run, with_for_update=True)
        session.refresh(row)
        index = _index(session, site_id)
        current = _manifest(session, index)
        _deployed(session, settings, current, "index" if sync else "search")
        _require(
            run.status == "running"
            and run.cancel_requested_at is None
            and run.site_id == site_id
            and run.account_id == index.account_id
            and row.enabled
            and row.status == "ready"
            and account_revision(row) == pin
            and _matches(run, policy)
            and media_policy(current, digest, attachment_id) == policy
        )
        repo = SiteKnowledgeRepository(session)

        if sync:
            _capacity(repo, index, attachment_id, media_limit, settings)
            repo.upsert_document_with_chunks(
                site_id=index.site_id,
                post_id=attachment_id,
                source_type="media",
                source_id=attachment_id,
                parent_post_id=None,
                post_type="attachment",
                post_status="inherit",
                title="",
                url="",
                modified_gmt="",
                content_hash=digest,
                run_id=run_id,
                chunks=[
                    dict(
                        chunk_index=0,
                        chunk_text="",
                        embedding=vector,
                        embedding_model=VL_SPACE_ID,
                        metadata={"embedding_input": "image_pixels.v1"},
                    )
                ],
            )
            media_projection.commit_changes(
                session, settings, index, {attachment_id}, replacement=replacement
            )
            return [attachment_id]
        retrieval_started = perf_counter()
        visible = None
        if managed:
            # Recheck publication after the provider round trip, not just chunk existence.
            visible = {aid for aid, _ in media_projection.published_pixels(
                session, index, current["items"]
            )}
            projection = media_projection.ready(session, settings, index, current["items"])
        ids = media_projection.search(
            session, projection, index, current["items"], vector, center, published=visible
        )
        _log_media_search_timing(
            settings,
            run_id=run_id,
            embedding_ms=embedding_ms,
            retrieval_ms=round((perf_counter() - retrieval_started) * 1000, 1),
            total_ms=round((perf_counter() - started) * 1000, 1),
        )
        return ids


def _withdrawal_valid(items: Any, generation: Any) -> bool:
    return _manifest_valid(items, generation) and len(items) <= 100


def _manifest_valid(items: Any, generation: Any, *, allow_empty: bool = False) -> bool:
    return bool(
        isinstance(generation, str)
        and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", generation)
        and isinstance(items, dict)
        and (allow_empty or bool(items))
        and all(
            isinstance(k, str)
            and re.fullmatch(r"[1-9][0-9]{0,9}", k)
            and int(k) <= 2147483647
            and isinstance(v, str)
            and re.fullmatch("[a-f0-9]{64}", v)
            for k, v in items.items()
        )
    )


def _generation() -> str:
    generation = uuid4().hex
    # Generate a value that the signed withdrawal guard will accept unchanged.
    while find_runtime_data_guard_finding(generation):
        generation = uuid4().hex
    return generation


def host_revision(cfg: dict[str, Any], items: dict[str, str]) -> dict[str, Any]:
    generation = _generation()
    previous = cfg["generation"]
    epochs = cfg.get("host_epochs", {})
    incremental = set(cfg.get("incremental_items", []))
    return {
        **cfg,
        "items": items,
        "previous_generation": previous,
        # Only a trusted host diff can mark an update, not the artifact request itself.
        "incremental_items": sorted(
            k
            for k, digest in items.items()
            if k in incremental
            or ((cfg["items"] or "previous_generation" in cfg) and cfg["items"].get(k) != digest)
        ),
        "generation": generation,
        "host_epochs": {
            k: epochs.get(k, previous) if cfg["items"].get(k) == v else generation
            for k, v in items.items()
        },
    }


def withdraw_media(
    settings: Settings, site_id: str, items: dict[str, str], generation: str
) -> None:
    """One locked transaction. A regrant must use a fresh generation even for identical bytes."""
    _require(
        settings.environment in {"test", "development", "production"}
        and settings.site_knowledge_vector_backend in {"postgres_json", "zilliz_cloud"}
        and _withdrawal_valid(items, generation)
    )
    with get_session(settings.database_url) as session:
        index = _index(session, site_id)
        row = session.get(ServiceSetting, index.site_id, with_for_update=True)
        if not row or row.setting_kind != MEDIA or not row.config_json:
            raise ProviderExecutionError(
                "provider.invalid_request", "Missing grant", retryable=False
            )
        managed = _deployed(session, settings, row.config_json, "withdraw")
        _require(row.config_json.get("generation") == generation)
        if managed:
            _require(all(row.config_json["items"].get(k) == v for k, v in items.items()))
        remaining = dict(row.config_json["items"])
        repo = SiteKnowledgeRepository(session)
        changed: set[int] = set()
        for key, digest in items.items():
            if remaining.get(key) == digest:
                del remaining[key]
                changed.add(int(key))
            current = repo.document_content_hash(
                site_id=index.site_id, source_type="media", source_id=int(key)
            )
            if managed:
                chunks = session.scalars(select(SiteKnowledgeChunk.content_hash).where(
                    SiteKnowledgeChunk.site_id == index.site_id,
                    SiteKnowledgeChunk.source_type == "media",
                    SiteKnowledgeChunk.source_id == int(key),
                ))
                _require(not current or current == digest)
                _require(all(value == digest for value in chunks))
            if current == digest or managed:
                changed.add(int(key))
                repo.delete_source_index(
                    site_id=index.site_id, source_type="media", source_id=int(key)
                )
        if remaining != row.config_json["items"]:
            row.config_json = (
                host_revision(row.config_json, remaining)
                if row.config_json.get("host_sync_v1") or managed
                else {**row.config_json, "items": remaining}
            )
        media_projection.commit_changes(session, settings, index, changed)


SURFACE = "wordpress_native_media_v1"


def _matches(run: RunRecord, policy: dict[str, Any]) -> bool:
    saved = run.policy_json or {}
    return saved.get("allow_fallback") is False and json.dumps(
        saved.get(MEDIA), sort_keys=True
    ) == json.dumps(policy[MEDIA], sort_keys=True)


def _capacity(
    repo: SiteKnowledgeRepository,
    index: Site,
    aid: int,
    limit: int | None,
    settings: Settings,
) -> None:
    source = (index.metadata_json or {})["media_source_site"]
    media_count = (
        repo.lock_account_and_count_documents(index.account_id or "", source_type="media")
        if limit and limit > 0
        else 0
    )
    documents, chunks = repo.site_storage(source, lock=True)
    exists, counted = repo.document_occupancy(
        site_id=index.site_id,
        source_type="media",
        source_id=aid,
    )
    if (
        (not exists and documents >= settings.site_knowledge_max_indexed_documents_per_site)
        or (
            chunks >= settings.site_knowledge_max_indexed_chunks_per_site
            and not repo.count_chunks_for_source(
                site_id=index.site_id,
                source_type="media",
                source_id=aid,
                include_stale=True,
            )
        )
        or (not counted and limit and limit > 0 and media_count >= limit)
    ):
        raise ProviderExecutionError(
            "site_knowledge.capacity_exhausted", "Site index capacity reached", retryable=False
        )


def validate_media(request: RuntimeRequest) -> None:
    data = request.input_payload
    fields = {"media_surface", "write_posture", "direct_wordpress_write", "action"}
    action = data.get("action")
    valid = False
    if action == "search":
        q = data.get("query")
        valid = (
            request.ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY
            and set(data) == fields | {"query"}
            and isinstance(q, str)
            and 0 < len(q.strip()) <= 500
            and q == q.strip()
        )
    elif action == "withdraw":
        valid = (
            request.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY
            and set(data) == fields | {"items", "generation"}
            and _withdrawal_valid(data.get("items"), data.get("generation"))
        )
    elif action == "index":
        if "generation" in data:
            fields.add("generation")
        fields.update({"attachment_id", "sha256"})
        fields.add("source_artifact_id")
        if data.get("operation_source") == "admin_continue":
            fields.add("operation_source")
        aid = data.get("attachment_id")
        digest = data.get("sha256")
        ref = data.get("source_artifact_id", "")
        valid = bool(
            request.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY
            and set(data) == fields
            and ("generation" not in data
                 or _manifest_valid({}, data["generation"], allow_empty=True))
            and type(aid) is int
            and 0 < aid <= 2147483647
            and isinstance(digest, str)
            and re.fullmatch("[a-f0-9]{64}", digest)
            and (isinstance(ref, str) and re.fullmatch("art_[0-9a-f]{32}", ref))
        )
    if not (
        valid
        and data["media_surface"] == SURFACE
        and data["write_posture"] == "suggestion_only"
        and data["direct_wordpress_write"] is False
        and request.contract_version == SITE_KNOWLEDGE_CONTRACTS[request.ability_name]
        and request.execution_kind == "knowledge"
        and request.profile_id == SITE_KNOWLEDGE_PROFILE_ID
        and request.execution_pattern == "inline"
        and request.data_classification == "internal"
        and request.storage_mode == "result_only"
        and request.explicit_zero_retries
        and request.retry_max == 0
        and request.policy.get("allow_fallback") is False
        and request.idempotency_key
        and not (
            request.callback_url
            or request.task_backend
            or request.workflow_id
            or request.skill_id
            or request.canonical_run_id
        )
    ):
        raise RuntimeExecutionContractError("site_knowledge.scope_invalid", "Invalid media request")


def admit_media(session: Session, settings: Settings, request: RuntimeRequest) -> dict[str, Any]:
    d = request.input_payload
    if (
        settings.environment not in {"test", "development", "production"}
        or settings.site_knowledge_vector_backend not in {"postgres_json", "zilliz_cloud"}
    ):
        raise RuntimeErrorBase(403, "site_knowledge.scope_invalid", "Media pilot unavailable")
    try:
        index = _index(session, request.site_id)
        if d["action"] == "withdraw":
            row = session.get(ServiceSetting, index.site_id)
            _require(row and row.setting_kind == MEDIA and row.config_json)
            assert row and row.config_json
            _deployed(session, settings, row.config_json, "withdraw")
            return {"withdraw": sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()}
        cfg = _manifest(session, index)
        managed = _deployed(session, settings, cfg, d["action"])
        aid = d.get("attachment_id", 0)
        digest = d["sha256"] if aid else sha256(d["query"].encode()).hexdigest()
        if aid and managed:
            _require(d.get("generation") == cfg["generation"] and "operation_source" not in d)
        else:
            _require("generation" not in d and (not aid or cfg["items"].get(str(aid)) == digest))
        pin = dict(media_policy(cfg, digest, aid)[MEDIA])
        if aid and cfg.get("host_sync_v1"):
            pin[RECOVERY_PROOF] = image_recovery_proof(
                cfg, str(aid), str(aid) in cfg.get("incremental_items", [])
            )
        return pin
    except ProviderExecutionError:
        raise RuntimeErrorBase(
            403, "site_knowledge.scope_invalid", "Media not authorized"
        ) from None


def dispatch_media(
    settings: Settings,
    service: RuntimeProviderExecutionService,
    store: ArtifactStore,
    run: RunRecord,
    data: dict[str, Any],
    limit: int | None,
) -> list[int]:
    action = data["action"]
    _require(
        run.status == "running"
        and run.cancel_requested_at is None
        and run.data_classification == "internal"
        and (run.policy_json or {}).get("allow_fallback") is False
    )
    aid = data.get("attachment_id", 0)
    jpeg = b""
    if action == "withdraw":
        withdraw_media(settings, run.site_id, data["items"], data["generation"])
        ids = []
    else:
        if action == "index":
            with get_session(settings.database_url) as session:
                loaded = load_artifact_input(
                    session,
                    store,
                    site_id=run.site_id,
                    artifact_id=data["source_artifact_id"],
                    max_bytes=1024 * 1024,
                )
                jpeg = loaded.content_bytes
                _require(
                    loaded.content_type == "image/jpeg"
                    and sha256(jpeg).hexdigest() == data["sha256"]
                )
        ids = execute_media(
            settings,
            service,
            run.run_id,
            attachment_id=aid,
            jpeg=jpeg,
            query=data.get("query", ""),
            media_limit=limit,
            generation=data.get("generation"),
        )
    return ids


def media_result(
    session: Session, run: RunRecord, data: dict[str, Any], ids: list[int],
    settings: Settings | None = None,
) -> dict[str, Any]:
    """The caller holds the refreshed run and grant locks through terminal commit."""
    action = data["action"]
    results = []
    if action != "withdraw":
        index = _index(session, run.site_id)
        cfg = _manifest(session, index)
        if settings:
            _deployed(session, settings, cfg, action)
        aid = data.get("attachment_id", 0)
        digest = data["sha256"] if aid else sha256(data["query"].encode()).hexdigest()
        _require(
            run.account_id == index.account_id
            and run.data_classification == "internal"
            and _matches(run, media_policy(cfg, digest, aid))
            and all(str(i) in cfg["items"] for i in ids)
        )
        results = [{"attachment_id": i, "sha256": cfg["items"][str(i)]} for i in ids]
    return dict(
        media_surface=SURFACE,
        site_id=run.site_id,
        action=action,
        results=results,
        write_posture="suggestion_only",
        direct_wordpress_write=False,
    )
