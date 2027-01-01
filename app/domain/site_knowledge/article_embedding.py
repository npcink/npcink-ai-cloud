"""Site-scoped text embedding grants. Never deserialize from a WP request."""

from __future__ import annotations

from dataclasses import KW_ONLY, dataclass
from datetime import UTC
from functools import lru_cache
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.adapters.providers.registry import execution_connections_by_provider
from app.adapters.providers.route_identity import provider_connection_route
from app.core.db import get_session
from app.core.models import ProviderConnection, ServiceSetting, Site
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.site_knowledge.contracts import NATIVE_ARTICLES_SURFACE, valid_article_change
from app.domain.site_knowledge.vector_profile_contract import (
    RERANK_MODEL,
    SITE_KNOWLEDGE_VECTOR_BASE_URL,
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
    VL_CONNECTION_ID,
    VL_MODEL,
    VL_PROBE_REVISION,
    VL_SPACE_ID,
)

# Operator-confirmed full 32K context per query/document pair, including template.
# Only short text pairs, never additional chunks. See native reader contract.
ARTICLE_RANK_CAP = 3 * 32768
ANSWER_QUERY = "site_answer_query_sha256"
ARTICLE_SPACE = "native_article_embedding_space"


def account_revision(row: ProviderConnection) -> str:
    # A provider's short route identity alone may survive credential rotation.
    route = provider_connection_route(row)
    return sha256(
        f"{row.connection_id}:{route.identity}:{row.secret_ciphertext}".encode()
    ).hexdigest()


def source_binding(row: ProviderConnection) -> str:
    """Durable Cloud connection instance, not a claim about an upstream account ID."""
    created = row.created_at
    if created.tzinfo is not None:
        created = created.astimezone(UTC).replace(tzinfo=None)
    route = provider_connection_route(row)
    identity = f"{created.isoformat()}:{route.image_identity}"
    return "source:v1:" + sha256(identity.encode()).hexdigest()


def is_source_binding(binding: object) -> bool:
    return isinstance(binding, str) and binding.startswith("source:v1:")


def matches_source(row: ProviderConnection, binding: object) -> bool:
    # Old pins are one-way hashes. Never infer their source after a mismatch.
    return binding == (source_binding(row) if is_source_binding(binding) else account_revision(row))


def dispatch_pin(row: ProviderConnection, binding: str) -> dict[str, str]:
    # The legacy grant itself already pins its credential. Withdrawals have no quote.
    if is_source_binding(binding):
        return {"dispatch_revision": account_revision(row)}
    return {}


@dataclass(frozen=True, slots=True)
class ArticleEmbeddingGrant:
    """Host attests a successful single-text probe and a separate operator quote."""

    site_id: str
    account_revision: str
    probe_revision: str
    price_revision: str
    price_input: float
    max_input_tokens: int

    _: KW_ONLY
    read_index: str = ""
    manifest: str = ""
    managed: bool = False
    incremental: bool = False
    pages: bool = False
    reference_search: bool = False
    site_answer: bool = False
    rank_price: float | None = None
    rank_revision: str = ""
    retrieval: str = "postgres_json"
    deployment: str = ""
    native_search: bool = False
    development_policy: bool = False


    def available_in(self, environment: str) -> bool:
        if environment in ("development", "test"):
            return self.deployment in ("", environment)
        return (environment == "production" and self.deployment == environment
                and self.managed and self.retrieval == "milvus")

    def allows_surface(self, environment: str, *, change: bool, payload: dict) -> bool:
        if not self.available_in(environment):
            return False
        if environment != "production" and not self.development_policy:
            return True
        if change:
            # permits_refresh validates the full change before dispatch.
            return self.incremental and (
                not payload.get("documents") or payload["documents"][0].get("post_type") == "post"
            )
        return (self.native_search and self.rank_price is None
                and payload.get("search_surface") == NATIVE_ARTICLES_SURFACE)

    @property
    def binding(self) -> dict[str, str]:
        binding = {"space": VL_SPACE_ID, "account": self.account_revision}
        if self.read_index:
            binding.update(index=self.read_index, manifest=self.manifest)
        if self.development_policy:
            binding["policy"] = NEW_ARTICLE_POLICY
        if self.deployment:
            binding["deployment"] = self.deployment
        if self.retrieval == "milvus":
            binding["retrieval"] = self.retrieval
        return binding

    def quote(
        self, session: Session, site_id: str, *, sync: bool = False
    ) -> dict[str, object] | None:
        if (
            site_id != self.site_id
            or not site_id
            or self.probe_revision != VL_PROBE_REVISION
            or not isinstance(self.price_revision, str)
            or not self.price_revision.strip()
            or type(self.price_input) not in (float, int)
            or not 0 <= self.price_input <= 1e9
            or type(self.max_input_tokens) is not int
            or not 0 < self.max_input_tokens <= 32768
        ):
            return None
        if self.managed:
            # Revocation after admission must follow normal run failure/claim cleanup.
            try:
                current = _configured_reader(session, site_id)
            except RuntimeErrorBase:
                return None
            if current != self:
                return None
        if self.read_index and not self.owns_index(session, site_id):
            return None
        rows = session.scalars(
            select(ProviderConnection)
            .where(ProviderConnection.enabled.is_(True))
            .options(defer(ProviderConnection.secret_ciphertext))
            .execution_options(populate_existing=True)
        )
        sources = execution_connections_by_provider(rows).get(SITE_KNOWLEDGE_VECTOR_PROVIDER_ID, [])
        if len(sources) != 1:
            return None
        row = sources[0]
        if (
            row.connection_id == VL_CONNECTION_ID
            or row.provider_type != SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
            or row.source_role != "execution_source"
            or row.status != "ready"
            or row.base_url != SITE_KNOWLEDGE_VECTOR_BASE_URL
            or not row.secret_ciphertext
            or not matches_source(row, self.account_revision)
        ):
            return None
        return {
            "unit": "per_million_tokens_cny",
            **dispatch_pin(row, self.account_revision),
            "source": "operator_embedding_price_cny",
            "revision": self.price_revision,
            "model_id": VL_MODEL,
            "price_input": self.price_input,
            "route": provider_connection_route(row).identity,
            "max_input_tokens": 3600 if sync and self.incremental else self.max_input_tokens,
        }

    def owns_index(self, session: Session, site_id: str) -> bool:
        if self.site_id != site_id or not self.read_index:
            return False
        source = session.get(Site, site_id, populate_existing=True)
        target = session.get(Site, self.read_index, populate_existing=True)
        if (
            not source
            or not target
            or (source.metadata_json or {}).get("article_source_site")
            or source is target
            or not source.account_id
            or source.account_id != target.account_id
            or source.status != "active"
            or target.status != "active"
            or not self.manifest
            or (target.metadata_json or {}).get("digest") != self.manifest
            or (target.metadata_json or {}).get("article_source_site") != site_id
        ):
            return False
        return True

    def rank_quote(self, embedding: dict[str, object]) -> dict[str, object] | None:
        if not (self.managed and self.read_index and self.rank_price and self.rank_revision):
            return None
        return {
            **embedding,
            "source": "operator_rerank_price_cny",
            "model_id": RERANK_MODEL,
            "revision": self.rank_revision,
            "price_input": self.rank_price,
            "max_input_tokens": ARTICLE_RANK_CAP,
        }

    def permits_refresh(self, payload: dict) -> bool:
        return (
            self.managed and self.incremental and bool(self.read_index)
            and valid_article_change(payload)
            and (not payload["documents"] or payload["documents"][0]["post_type"] == "post"
                 or self.pages)
        )


def has_article_partition(session: Session, site_id: str) -> bool:
    """An absent reader must not expose the other side of a managed index."""
    owner = Site.metadata_json["article_source_site"].as_string()
    return session.scalar(select(Site.site_id).where(
        ((Site.site_id == site_id) & owner.is_not(None)) | (owner == site_id)
    ).limit(1)) is not None


def rejects_parallel_write(session: Session, site_id: str, payload: dict) -> bool:
    """A reader binding never grants deletion of the source site's old text roots."""
    if "index_surface" in payload:
        return False  # Authenticated separately at admission and execution.
    if payload.get("documents") or payload.get("withdrawn_post_ids"):
        return True
    if "source_items" in payload:
        return any(
            item["source_type"] != "media" for item in payload["source_items"]
        ) and (session.get(ServiceSetting, reader_key(site_id)) is not None
               or has_article_partition(session, site_id))
    return bool(payload.get("maintenance") or not (
        payload.get("media_items") or payload.get("withdrawn_comment_ids")
    ))


def reader_key(site_id: str) -> str:
    return "native_articles_" + sha256(site_id.encode()).hexdigest()[:48]


# Operator-owned policy, never a request field or a copy of another site's reader.
NEW_ARTICLE_POLICY = "new_wordpress_article_delivery"


def _article_policy(session: Session, deployment: str = "production") -> dict | None:
    row = session.get(ServiceSetting, NEW_ARTICLE_POLICY, populate_existing=True)
    if not (row and row.setting_kind == NEW_ARTICLE_POLICY and row.enabled
            and row.status == "ready" and isinstance(row.config_json, dict)):
        return None
    cfg = row.config_json
    if not (deployment in {"production", "development"} and cfg.get("deployment") == deployment
            and cfg.get("incremental") is True
            and cfg.get("retrieval") == "milvus"
            and cfg.get("probe_revision") == VL_PROBE_REVISION
            and all(isinstance(cfg.get(k), str) and cfg[k].strip()
                    for k in ("account_revision", "price_revision"))
            and type(cfg.get("price_input")) in (float, int) and 0 < cfg["price_input"] <= 1e9):
        return None
    return cfg


def bind_new_article_index(
    session: Session, site: Site, *, deployment: str = "production"
) -> None:
    """Only from a new, activated Addon exchange, under the account lock."""
    cfg = _article_policy(session, deployment)
    if not cfg or not site.account_id or site.status != "active":
        return
    key = reader_key(site.site_id)
    index = "articles_" + key.removeprefix("native_articles_")
    if (session.get(ServiceSetting, key) or session.get(Site, index)
            or has_article_partition(session, site.site_id)):
        return
    probe = ArticleEmbeddingGrant(
        site.site_id, cfg["account_revision"], cfg["probe_revision"],
        cfg["price_revision"], cfg["price_input"], 1024,
    )
    if not probe.quote(session, site.site_id):
        return
    digest = sha256(f"{site.account_id}:{site.site_id}:{index}:{VL_SPACE_ID}".encode()).hexdigest()
    session.add(Site(site_id=index, account_id=site.account_id, name="Article index",
                     metadata_json={"article_source_site": site.site_id, "digest": digest}))
    session.add(ServiceSetting(
        setting_id=key, setting_kind="native_article_reader", enabled=True, status="ready",
        config_json={"site_id": site.site_id, "index": index, "manifest": digest,
                     "deployment": deployment, "retrieval": "milvus",
                     "policy": NEW_ARTICLE_POLICY, "account_revision": cfg["account_revision"],
                     "incremental": True, "native_search": cfg.get("native_search") is True},
    ))
    session.flush()


@lru_cache(maxsize=1)
def _reader(
    site: str,
    index: str,
    digest: str,
    revision: str,
    price_id: str,
    price: float,
    probe: str,
    rank_price: float | None,
    rank_revision: str,
    incremental: bool,
    retrieval: str,
    pages: bool,
    reference_search: bool,
    site_answer: bool,
    deployment: str,
    native_search: bool,
    development_policy: bool,
) -> ArticleEmbeddingGrant:
    return ArticleEmbeddingGrant(
        site,
        revision,
        probe,
        price_id,
        price,
        1024,
        incremental=incremental,
        pages=pages,
        reference_search=reference_search,
        site_answer=site_answer,
        deployment=deployment,
        native_search=native_search,
        development_policy=development_policy,
        retrieval=retrieval,
        read_index=index,
        manifest=digest,
        managed=True,
        rank_price=rank_price,
        rank_revision=rank_revision,
    )


def _configured_reader(session: Session, site_id: str) -> ArticleEmbeddingGrant | None:
    row = session.get(ServiceSetting, reader_key(site_id), populate_existing=True)
    if row is None:
        return None
    cfg = row.config_json
    policy_ready = True
    if isinstance(cfg, dict) and "policy" in cfg:
        if (cfg["policy"] != NEW_ARTICLE_POLICY
                or cfg.get("deployment") not in ("production", "development")
                or cfg.get("retrieval") != "milvus"
                or not isinstance(cfg.get("account_revision"), str) or not cfg["account_revision"]):
            raise RuntimeErrorBase(503, "site_knowledge.index_not_ready", "Invalid binding")
        policy = _article_policy(session, cfg["deployment"])
        # Preserve storage and free withdrawals, but never fall back to a cached quote.
        if not policy or policy["account_revision"] != cfg["account_revision"]:
            policy_ready = False
        else:
            cfg = dict(
                cfg, price_input=policy["price_input"], price_revision=policy["price_revision"],
                probe_revision=policy["probe_revision"],
                native_search=(cfg.get("native_search") is True
                               and policy.get("native_search") is True),
            )
    if (
        row.setting_kind != "native_article_reader"
        or not row.enabled
        or row.status != "ready"
        or not isinstance(cfg, dict)
        or cfg.get("site_id") != site_id
        or cfg.get("deployment", "") not in ("", "test", "development", "production")
        or (cfg.get("deployment") == "production" and cfg.get("retrieval") != "milvus")
        or cfg.get("retrieval", "postgres_json") not in ("postgres_json", "milvus")
        or not all(
            isinstance(cfg.get(k), str) and cfg[k].strip()
            for k in ("index", "manifest", "account_revision")
        )
        or (policy_ready and not (
            type(cfg.get("price_input")) in (int, float) and 0 < cfg["price_input"] <= 1e9
            and all(isinstance(cfg.get(k), str) and cfg[k].strip()
                    for k in ("price_revision", "probe_revision"))
        ))
    ):
        raise RuntimeErrorBase(503, "site_knowledge.index_not_ready", "Article reader unavailable")
    rank = cfg.get("rerank")
    if "rerank" in cfg and not (
        isinstance(rank, dict)
        and set(rank) == {"model", "revision", "price_input", "max_input_tokens"}
        and type(rank["max_input_tokens"]) is int
        and rank["max_input_tokens"] == ARTICLE_RANK_CAP
        and rank["model"] == RERANK_MODEL
        and isinstance(rank["revision"], str)
        and rank["revision"].strip()
        and type(rank["price_input"]) in (int, float)
        and 0 < rank["price_input"] <= 1e9
    ):
        raise RuntimeErrorBase(503, "site_knowledge.index_not_ready", "Invalid ranking quote")
    return _reader(
        site_id,
        cfg["index"],
        cfg["manifest"],
        cfg["account_revision"],
        cfg["price_revision"] if policy_ready else "",
        cfg["price_input"] if policy_ready else -1,
        cfg["probe_revision"] if policy_ready else "",
        rank["price_input"] if rank else None,
        rank["revision"] if rank else "",
        cfg.get("incremental") is True,
        cfg.get("retrieval", "postgres_json"),
        cfg.get("pages") is True,
        cfg.get("reference_search") is True,
        cfg.get("site_answer_internal_query") is True,
        cfg.get("deployment", ""),
        policy_ready and cfg.get("native_search") is True,
        "policy" in cfg and cfg.get("deployment") == "development",
    )


def configured_reader(database_url: str, site_id: str) -> ArticleEmbeddingGrant | None:
    with get_session(database_url) as session:
        return _configured_reader(session, site_id)


def article_fence(
    session: Session,
    grant: ArticleEmbeddingGrant,
    post_id: int,
    revision: int,
    *,
    admit: bool = False,
    lock: bool = False,
) -> bool:
    """Keep the source high-water mark even after withdrawal or a failed run."""
    site = session.get(
        Site, grant.read_index, with_for_update=admit or lock, populate_existing=True
    )
    if not site or not grant.owns_index(session, grant.site_id):
        return False
    metadata = dict(site.metadata_json or {})
    versions = dict(metadata.get("article_revisions", {}))
    key = str(post_id)
    if not admit:
        return versions.get(key) == revision
    if revision <= versions.get(key, 0):
        return False
    # One integer per changed post, not a pending-run buffer. Same-key retries
    # return the previously admitted run before entering this transaction.
    versions[key] = revision
    site.metadata_json = {**metadata, "article_revisions": versions}
    session.flush()
    return True


def _configured_for_change(session: Session, site_id: str) -> ArticleEmbeddingGrant | None:
    try:
        return _configured_reader(session, site_id)
    except RuntimeErrorBase:
        return None
