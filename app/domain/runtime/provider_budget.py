from __future__ import annotations

import hmac
import json
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from sqlalchemy import and_, inspect, or_, select, text
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.adapters.providers.base import (
    ProviderAdapter,
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
    require_request_context_budget,
)
from app.adapters.providers.compatibility import (
    DEFAULT_OUTPUT_TOKEN_BUDGET,
    OUTPUT_TOKEN_LIMIT_KEYS,
    NormalizedProviderUsage,
    estimate_provider_input_tokens,
)
from app.adapters.providers.openai import (
    model_metadata_override,
    normalize_provider_image_output_hosts,
)
from app.adapters.providers.registry import (
    EXECUTION_PROVIDER_SOURCE_ROLES,
    _decrypt_connection_credential,
    connection_can_supply_credential,
    execution_connections_by_provider,
)
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.providers.siliconflow import MediaEmbeddingUsage, SiliconFlowProviderAdapter
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.adapters.repositories.commercial_credit_repository import CommercialCreditRepository
from app.core.config import Settings
from app.core.db import begin_sqlite_write, build_postgres_advisory_lock_material
from app.core.error_taxonomy import PROVIDER_BUDGET_DISPATCH_REPLAYED
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    ProviderBudgetClaim,
    ProviderBudgetCounter,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceSetting,
)
from app.domain.catalog.pricing import (
    TEXT_PRICE_CNY,
    TEXT_PRICE_FIELDS,
    CnyTextCostEstimate,
    cny_image_rate,
    cny_text_rates,
    estimate_cny_text_cost,
    read_image_price_cny,
    read_text_price_cny,
)
from app.domain.commercial.currency import CNY_AMOUNT_DECIMAL_PLACES, QUERY_COST_MODES, cny_amount
from app.domain.model_capabilities.evidence import (
    image_dispatch_fingerprint,
    verified_route_instance_ids,
)
from app.domain.provider_connections.admission import saved_connection_allowed
from app.domain.provider_connections.model_allowlist import (
    hosted_candidate_catalog_block,
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.model_identity import (
    catalog_model_namespace,
    connection_runtime_provider_id,
    resolve_runtime_model_id,
)
from app.domain.routing.models import FROZEN_TEXT_ROUTES
from app.domain.runtime.provider_budget_policy import (
    CONNECTION_SPEND_BUDGET,
    budget_account_provider_id,
    cny_budget_policy_view,
    has_cny_budget_marker,
    invalid_native_budget_container,
)
from app.domain.site_knowledge.article_embedding import (
    ANSWER_QUERY,
    ARTICLE_SPACE,
    ArticleEmbeddingGrant,
    article_fence,
    is_source_binding,
    matches_source,
)
from app.domain.site_knowledge.contracts import (
    SITE_KNOWLEDGE_SEARCH_ABILITY,
    SITE_KNOWLEDGE_SYNC_ABILITY,
)
from app.domain.site_knowledge.index_budget import attribute_index_claim
from app.domain.site_knowledge.vector_profile_contract import (
    RERANK_MODEL,
    SITE_KNOWLEDGE_VECTOR_PROVIDER_ID,
    VL_CONNECTION_ID,
    VL_MODEL,
    matches_vl_profile,
)

SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET = "provider_account_spend_budget"
IMAGE_PROMPT_ROUTE = "image_prompt_text_route"
DEFAULT_WARNING_RATIO = 0.8
_CNY = "CNY"


def _knowledge_quote_fields(policy: dict[str, Any]) -> set[str]:
    fields = {"model_id", "route", "unit", "source", "revision", "price_input", "max_input_tokens"}
    binding = policy.get(ARTICLE_SPACE)
    if isinstance(binding, dict) and is_source_binding(binding.get("account")):
        fields.add("dispatch_revision")
    return fields


def has_saved_text_price_cny(policy: dict[str, object]) -> bool:
    candidates = policy.get("routing_candidates")
    return isinstance(candidates, list) and any(
        isinstance(item, dict) and TEXT_PRICE_CNY in item for item in candidates
    )


@dataclass(frozen=True, slots=True)
class NativeTextBudgetAttempt:
    provider_id: str
    model_id: str
    instance_id: str
    retry_count: int


@dataclass(frozen=True, slots=True)
class NativeTextBudgetClaimReceipt:
    claim_ids: tuple[str, ...]
    estimated_cost_cny: float
    warning: bool
    replayed: bool = False  # an existing receipt is not a new dispatch permit
    dispatch_request: ProviderExecutionRequest | None = field(default=None, repr=False)

    def require_dispatch(self) -> ProviderExecutionRequest:
        if self.replayed or self.dispatch_request is None:
            raise ProviderExecutionError(
                PROVIDER_BUDGET_DISPATCH_REPLAYED,
                "provider dispatch already has a budget receipt; not sent again", retryable=False,
            )
        return self.dispatch_request


@dataclass(frozen=True, slots=True)
class NativeTextBudgetSettlement:
    day_claim_id: str
    estimate: CnyTextCostEstimate | None
    replayed: bool
    _consume: Callable[[NativeTextBudgetSettlement, Session, ProviderCallRecord], None] | None = (
        field(default=None, init=False, repr=False, compare=False)
    )

    def consume(self, session: Session, provider_call: ProviderCallRecord) -> CnyTextCostEstimate:
        """Use the original settlement once, inside its call transaction."""
        if self._consume is None or self.estimate is None:
            raise ValueError("native CNY metering requires a live dispatched settlement")
        self._consume(self, session, provider_call)
        return self.estimate


VL_CREDENTIAL_PROBE = "admin.vl_credential_probe"


def _vl_probe(run: RunRecord, attempt: NativeTextBudgetAttempt) -> bool:
    return (
        inspect(run).transient and run.account_id is None and run.subscription_id is None
        and run.profile_id == run.ability_name == VL_CREDENTIAL_PROBE
        and run.site_id == "admin-capability-probe" and run.execution_kind == "embedding"
        and run.run_id.startswith("vl_probe_")
        and (run.policy_json or {}).get("input_kind") in ("text", "image")
        and attempt == NativeTextBudgetAttempt(
            SITE_KNOWLEDGE_VECTOR_PROVIDER_ID, VL_MODEL, "native_media_pixels.v1", 0,
        )
    )


def _admin_probe(run: RunRecord) -> bool:
    if not inspect(run).transient or run.account_id is not None or run.subscription_id is not None:
        return False
    if run.profile_id == "admin.image_delivery_probe":
        return (
            run.execution_kind == "image_generation" and run.run_id.startswith("image-probe-")
            and run.ability_name == "admin.provider_image_delivery_probe"
            and run.site_id == "admin_provider_connection_probe"
        )
    return (
        (run.profile_id, run.execution_kind) in {
            ("text.probe", "text"), ("image-generation.probe", "image_generation"),
        }
        and run.ability_name == "npcink-cloud/capability-probe"
        and run.site_id == "admin-capability-probe" and run.run_id.startswith("capability_probe_")
        and (run.policy_json or {}).get("capability_probe") is True
    )


IMAGE_PROBE_PROMPT = "A simple solid blue square."


class ProviderBudgetService:
    """Single pre-dispatch spend fuse for every hosted provider attempt."""

    def __init__(self, now_factory: Callable[[], datetime] | None = None, *,
                 article_grant: ArticleEmbeddingGrant | None = None,
                 article_settings: Settings | None = None) -> None:
        self.article_settings = article_settings
        self.article_grant = article_grant
        self.now_factory = now_factory or (lambda: datetime.now(UTC))

    def require_fresh_source_group(
        self, *, session: Session, run: RunRecord, provider_ids: tuple[str, ...],
    ) -> None:
        """Keep a repeat fan-out from selecting a different subset of funded sources."""
        self._lock_credit_account(session, run)
        self._lock_dispatch(session, f"source-group:{run.run_id}")
        if session.scalar(select(ProviderBudgetClaim.claim_id).where(
            ProviderBudgetClaim.run_id == run.run_id,
            ProviderBudgetClaim.provider_id.in_(provider_ids),
        ).limit(1)) is not None:
            raise ProviderExecutionError(
                PROVIDER_BUDGET_DISPATCH_REPLAYED,
                "provider dispatch already has a budget receipt; not sent again",
            )

    def validate_native_text_chain(
        self, *, execution_kind: str, policy: dict[str, object],
        routes: Sequence[tuple[NativeTextBudgetAttempt, str, int | None]],
    ) -> None:
        """Reject mixed or altered routes before any candidate can be sent."""
        saved = policy.get("routing_candidates")
        evidence = policy.get("routing_explainability")
        frozen = policy.get(FROZEN_TEXT_ROUTES)
        order = [attempt.instance_id for attempt, _, _ in routes]
        if (
            not routes or not isinstance(saved, list) or len(saved) != len(routes)
            or not isinstance(frozen, dict) or len(frozen) != len(routes)
            or not isinstance(evidence, dict) or evidence.get("candidate_order") != order
        ):
            raise self._native_budget_error("CNY chain requires the frozen text candidate order")
        for (attempt, endpoint, context_window), snapshot in zip(routes, saved, strict=True):
            if (
                not isinstance(snapshot, dict)
                or (snapshot.get("instance_id"), snapshot.get("endpoint_variant"),
                    snapshot.get("context_window"))
                != (attempt.instance_id, endpoint, context_window)
            ):
                raise self._native_budget_error("CNY chain requires the frozen text candidates")
            self._native_route(execution_kind, policy, attempt)

    def native_limits(
        self, session: Session, provider_ids: Iterable[str],
    ) -> tuple[dict[str, dict[str, Any]], float]:
        """Resolve static policy only; occupancy is checked by the actual reservation."""
        row = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        config = row.config_json if row is not None and row.enabled else None
        if not isinstance(config, dict) or invalid_native_budget_container(config):
            raise self._native_budget_error("valid explicit CNY day and month limits are required")
        providers = config.get("providers", {})
        policies = {}
        for provider_id in dict.fromkeys(provider_ids):
            account_provider_id = budget_account_provider_id(provider_id)
            policy = cny_budget_policy_view(providers.get(account_provider_id))
            if policy is None or policy["status"] != "ready":
                raise self._native_budget_error(
                    "valid explicit CNY day and month limits are required",
                )
            policies[provider_id] = policy
        return policies, self.warning_ratio(config)

    def claim_native_text(
        self, *, session: Session, run: RunRecord, provider_id: str,
        request: ProviderExecutionRequest,
    ) -> NativeTextBudgetClaimReceipt:
        """Reserve the frozen text request; only a fresh receipt authorizes dispatch."""
        attempt = NativeTextBudgetAttempt(
            provider_id, request.model_id, request.instance_id, request.retry_count,
        )
        if (
            request.run_id != run.run_id or request.site_id != run.site_id
            or request.execution_kind != "text"
        ):
            raise self._native_budget_error("CNY reservation requires a matching text request")
        dispatch_key, quote, quote_tag, endpoint = self._native_identity(run, attempt)
        if request.endpoint_variant != endpoint:
            raise self._native_budget_error("CNY request does not match the frozen text protocol")
        if any(rate is not None for rate in (
            request.price_input, request.price_output, request.price_cache_read,
            request.price_cache_write,
        )):
            raise self._native_budget_error("CNY text request cannot include legacy USD prices")
        dispatch_request, output_tokens = self._normalize_native_request(request)

        def reserve_amount() -> float:
            rates = cny_text_rates(quote)
            # Reserve at the worst input rate even when the vendor reports a cache hit/write.
            max_input_rate = max(
                rate for key, rate in rates.items() if key != "price_output" and rate is not None
            )
            context = require_request_context_budget(dispatch_request)
            estimated_input_tokens = (
                context.estimated_input_tokens if context is not None
                else estimate_provider_input_tokens(
                    dispatch_request.input_payload,
                    endpoint_variant=dispatch_request.endpoint_variant,
                )
            )
            input_tokens = max(1, estimated_input_tokens)
            usage = NormalizedProviderUsage(
                total_input_tokens=input_tokens, uncached_input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_tokens=0, cache_write_tokens=0,
            )
            estimate = estimate_cny_text_cost(usage, {**quote, "price_input": max_input_rate})
            if estimate.amount_cny is None:
                raise self._native_budget_error("CNY reservation has no exact cost estimate")
            return estimate.amount_cny

        return self._claim_native(
            session, run, provider_id, dispatch_request, dispatch_key, quote_tag, reserve_amount,
        )

    def _image_quote(
        self, policy: dict[str, Any], attempt: NativeTextBudgetAttempt,
    ) -> tuple[float, dict[str, object]]:
        rows = policy.get("routing_candidates") if isinstance(policy, dict) else None
        matches = [
            r for r in rows if isinstance(r, dict) and r.get("instance_id") == attempt.instance_id
        ] if isinstance(rows, list) else []
        row = matches[0] if len(matches) == 1 else None
        if (
            not isinstance(row, dict)
            or type(attempt.retry_count) is not int or attempt.retry_count != 0
            or (row.get("provider_id"), row.get("model_id"), row.get("instance_id"),
                row.get("endpoint_variant")) != (attempt.provider_id, attempt.model_id,
                                                 attempt.instance_id, "image_generations")
            or TEXT_PRICE_CNY in row or any(row.get(key) is not None for key in TEXT_PRICE_FIELDS)
        ):
            raise self._native_budget_error("expected one frozen CNY image target")
        quote = read_image_price_cny(row)
        if quote is None:
            raise self._native_budget_error("missing frozen CNY image quote")
        try:
            amount = cny_image_rate(quote)
            proof = quote.get("route_fingerprint")
            if not isinstance(proof, str) or not proof:
                raise ValueError
        except (ValueError, InvalidOperation, OverflowError):
            raise self._native_budget_error("invalid frozen CNY image quote") from None
        return amount, quote

    def _image_identity(
        self, run: RunRecord, attempt: NativeTextBudgetAttempt
    ) -> tuple[str, float]:
        if run.execution_kind != "image_generation":
            raise self._native_budget_error("expected an image generation run")
        amount, quote = self._image_quote(run.policy_json or {}, attempt)
        tag = self._stable_id(json.dumps((run.site_id, "image_generations", quote), sort_keys=True))
        return tag, amount

    def claim_native_image(
        self, *, session: Session, run: RunRecord, adapter: ProviderAdapter,
        request: ProviderExecutionRequest,
    ) -> NativeTextBudgetClaimReceipt:
        """Verify the actual dispatch target before reserving one image. No dispatch or commit."""
        attempt = NativeTextBudgetAttempt(
            adapter.provider_id, request.model_id, request.instance_id, request.retry_count,
        )
        tag, amount = self._image_identity(run, attempt)
        count = request.input_payload.get("n", 1)
        if (
            (request.run_id, request.site_id, request.ability_name, request.profile_id,
             request.execution_kind, request.endpoint_variant) != (
                run.run_id, run.site_id, run.ability_name, run.profile_id,
                run.execution_kind, "image_generations",
            )
            or type(count) is not int or count != 1 or request.budget_attempt_id
            or {"params", "extra"}.intersection(request.input_payload)
            or request.skip_legacy_text_cost
            or any(getattr(request, key) is not None for key in TEXT_PRICE_FIELDS)
        ):
            raise self._native_budget_error("expected a matching single-image CNY request")
        probe = _admin_probe(run)
        if probe and request.input_payload != {"prompt": IMAGE_PROBE_PROMPT, "n": 1}:
            raise self._native_budget_error("expected the fixed image probe")
        self.validate_image_route(
            session, run.policy_json or {}, attempt, adapter, first_probe=probe,
        )
        require_request_context_budget(request)
        return self._claim_native(
            session, run, attempt.provider_id,
            replace(request, input_payload={**request.input_payload, "n": 1}),
            self._native_key(run, attempt), tag, lambda: amount,
        )

    def validate_image_route(
        self, session: Session, policy: dict[str, Any], attempt: NativeTextBudgetAttempt,
        adapter: ProviderAdapter | None, *, first_probe: bool = False,
    ) -> None:
        _, quote = self._image_quote(policy, attempt)
        if adapter is None or adapter.provider_id != attempt.provider_id:
            raise self._native_budget_error("image adapter does not match the candidate")
        rows = session.scalars(select(ProviderConnection).where(
            ProviderConnection.enabled.is_(True),
            ProviderConnection.source_role.in_(EXECUTION_PROVIDER_SOURCE_ROLES),
        ).execution_options(populate_existing=True))
        sources = execution_connections_by_provider(rows).get(attempt.provider_id, [])
        if len(sources) != 1:
            raise self._native_budget_error("image dispatch requires a unique connection")
        source = sources[0]
        route = provider_connection_route(source)
        instance = session.get(CatalogInstance, attempt.instance_id, populate_existing=True)
        model = session.get(CatalogModel, attempt.model_id, populate_existing=True)
        current = read_image_price_cny(model.raw_json) if model else None
        config = source.config_json if isinstance(source.config_json, dict) else {}
        namespace = catalog_model_namespace(attempt.provider_id, config, source.provider_type)
        hosts = config.get("image_output_hosts", [])
        if isinstance(hosts, str):
            hosts = [host.strip() for host in hosts.split(",") if host.strip()]
        try:
            if not isinstance(hosts, list) or normalize_provider_image_output_hosts(
                hosts
            ) != getattr(
                adapter,
                "image_output_hosts",
                (),
            ):
                raise ValueError
        except ValueError:
            raise self._native_budget_error("image delivery hosts changed") from None
        override = model_metadata_override(
            route.overrides,
            resolve_runtime_model_id(attempt.model_id, namespace),
            attempt.model_id,
        )
        capabilities = override.get("image_capabilities")
        if (
            (isinstance(capabilities, dict) and capabilities.get("image_generation") is False)
            or instance is None or model is None or model.feature != "image_generation"
            or model.provider_id != attempt.provider_id
            or not connection_can_supply_credential(source)
            or (instance.provider_id, instance.model_id, instance.endpoint_variant)
            != (attempt.provider_id, attempt.model_id, "image_generations")
            or hosted_candidate_catalog_block(
                instance, model, provider_model_allowlist_from_connections(sources),
            )
            or not source.base_url or not source.base_url.strip()
            or getattr(adapter, "provider_connection_id", None) != source.connection_id
            or getattr(adapter, "connection_route", None) != route
            or not isinstance(getattr(adapter, "base_url", None), str)
            or getattr(adapter, "base_url", "").rstrip("/") != source.base_url.strip().rstrip("/")
            or getattr(adapter, "model_namespace_prefix", None) != namespace
            or current is None or current != quote or isinstance(current["price_per_image"], bool)
            or model.revision != quote["revision"]
            or quote["route_fingerprint"] != image_dispatch_fingerprint(instance, route)
            or (not first_probe and attempt.instance_id not in verified_route_instance_ids(
                CatalogRepository(session), instances=[instance], capability="image_generation",
                route_identities={attempt.provider_id: route},
            ))
        ):
            raise self._native_budget_error("image quote does not match the active route")

    def claim_embedding_segment(
        self,
        *,
        session: Session,
        run: RunRecord,
        request: ProviderExecutionRequest,
        provider: ProviderAdapter,
    ) -> Callable[
        [NormalizedProviderUsage | None], AbstractContextManager[NativeTextBudgetSettlement]
    ]:
        """One fixed text segment; price and cap must come from the admitted run."""
        provider_id = SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        quote = (
            run.policy_json.get("embedding_price_cny")
            if isinstance(run.policy_json, dict)
            else None
        )
        from hashlib import sha256

        policy = run.policy_json or {}
        text = request.input_payload.get("text")
        answer = (
            run.ability_name == "npcink-cloud/connector-runtime"
            and request.ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY
            and ARTICLE_SPACE in policy and self.article_grant is not None
            and self.article_grant.managed and self.article_grant.site_answer
            and not request.budget_attempt_id and isinstance(text, str)
            and policy.get(ANSWER_QUERY) == sha256(text.encode()).hexdigest()
        )
        if (
            run.status != "running"
            or run.cancel_requested_at is not None
            or (not answer and (run.ability_name != request.ability_name or run.ability_name
                not in (SITE_KNOWLEDGE_SYNC_ABILITY, SITE_KNOWLEDGE_SEARCH_ABILITY)))
            or (request.run_id, request.site_id) != (run.run_id, run.site_id)
            or request.execution_kind != "embedding"
            or request.endpoint_variant != "embeddings"
            or request.model_id != VL_MODEL
            or request.instance_id != f"{provider_id}-site-knowledge-embedding"
            or type(request.retry_count) is not int
            or request.retry_count != 0
            or any(getattr(request, field) is not None for field in TEXT_PRICE_FIELDS)
            or not isinstance(quote, dict)
            or set(quote) != _knowledge_quote_fields(policy)
            or quote["model_id"] != VL_MODEL
            or quote["source"] != "operator_embedding_price_cny"
            or type(quote["max_input_tokens"]) is not int
            or not 0 < quote["max_input_tokens"] <= 2147483647
            or set(request.input_payload) != {"text"}
            or not isinstance(request.input_payload["text"], str)
            or not request.input_payload["text"].strip()
            or len(request.input_payload["text"].encode()) > quote["max_input_tokens"]
        ):
            raise self._native_budget_error("invalid embedding request or frozen quote")
        article_policy = run.policy_json or {}
        shared = ARTICLE_SPACE in article_policy
        if shared and (self.article_grant is None
                       or self.article_grant.binding != article_policy[ARTICLE_SPACE]
                       or self.article_grant.quote(
                           session, run.site_id,
                           sync=run.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY
                       ) != quote):
            raise self._native_budget_error("article embedding authorization changed")
        if shared and run.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY:
            if not self.article_grant or not self.article_grant.managed or not (
                self.article_grant.incremental
            ):
                raise self._native_budget_error("managed article change required")
            # Match revision admission: account before the index site fence.
            self._lock_credit_account(session, run)
            change = article_policy.get("article_revision")
            if (not isinstance(change, list) or len(change) != 2
                    # Serialize with withdrawal admission until the budget commit, never HTTP.
                    or not article_fence(
                        session, self.article_grant, change[0], change[1], lock=True
                    )):
                raise self._native_budget_error("superseded article segment")
        slot = getattr(provider, "provider_connection_id", None) if shared else VL_CONNECTION_ID
        row = session.get(ProviderConnection, slot) if slot else None
        if (
            row is None
            or (shared and (self.article_grant is None
                            or not matches_source(row, self.article_grant.account_revision)))
            or (not shared and not matches_vl_profile(row))
            or not row.secret_ciphertext
            or type(provider) is not SiliconFlowProviderAdapter
            or provider.provider_id != provider_id
            or getattr(provider, "base_url", None) != row.base_url
            or getattr(provider, "extra_headers", None) != {}
            or not getattr(provider, "api_key", None)
            or getattr(provider, "provider_connection_id", None) != row.connection_id
            or getattr(provider, "connection_route", None)
            != (route := provider_connection_route(row))
            or quote["route"] != route.identity
            or (shared and (self.article_settings is None or not hmac.compare_digest(
                str(provider.api_key).encode(),
                _decrypt_connection_credential(self.article_settings, row).encode(),
            )))
        ):
            raise self._native_budget_error("embedding route is not verified")
        attempt = NativeTextBudgetAttempt(provider_id, VL_MODEL, request.instance_id, 0)
        key = self._dispatch_key(run, provider_id, VL_MODEL, 0, request.budget_attempt_id)
        tag = self._stable_id(
            json.dumps(
                (
                    run.site_id,
                    request.instance_id,
                    request.endpoint_variant,
                    request.input_payload["text"],
                    quote,
                ),
                sort_keys=True,
            )
        )
        if not request.budget_attempt_id:
            self.require_fresh_source_group(session=session, run=run, provider_ids=(provider_id,))
        return self._claim_input_tokens(session, run, attempt, key, tag, quote)

    def claim_rerank_group(
        self, *, session: Session, run: RunRecord, group: str, query: str, documents: list[str],
        provider: ProviderAdapter | None = None,
    ) -> Callable[
        [NormalizedProviderUsage | None], AbstractContextManager[NativeTextBudgetSettlement]
    ]:
        quote = (
            run.policy_json.get("rerank_price_cny") if isinstance(run.policy_json, dict) else None
        )
        if (
            run.ability_name != SITE_KNOWLEDGE_SEARCH_ABILITY or run.status != "running"
            or run.cancel_requested_at is not None or group not in ("exact", "semantic")
            or not isinstance(quote, dict)
            or set(quote) != _knowledge_quote_fields(run.policy_json or {})
            or quote["source"] != "operator_rerank_price_cny" or quote["model_id"] != RERANK_MODEL
            or type(quote["max_input_tokens"]) is not int
            or not 0 < quote["max_input_tokens"] <= 2147483647
            or sum(len(s.encode()) for s in [query, *documents]) > quote["max_input_tokens"]
        ):
            raise self._native_budget_error("missing rerank scope or frozen input quote")
        policy = run.policy_json or {}
        if ARTICLE_SPACE in policy:
            grant = self.article_grant
            embedding = grant.quote(session, run.site_id) if grant else None
            settings = self.article_settings
            if (
                not grant or not embedding or grant.binding != policy[ARTICLE_SPACE]
                or embedding != policy.get("embedding_price_cny")
                or grant.rank_quote(embedding) != quote
                or not settings or settings.environment not in {"development", "test"}
                or group != "semantic" or not 2 <= len(documents) <= 3
                # Allow at most 4KiB per pair including repeated query, leaving
                # most of each prepaid 32K context for protocol/template overhead.
                or any(len(query.encode()) + len(d.encode()) > 4096 for d in documents)
                or provider is None or type(provider) is not SiliconFlowProviderAdapter
            ):
                raise self._native_budget_error("article rerank authorization changed")
            slot = getattr(provider, "provider_connection_id", None)
            row = session.get(ProviderConnection, slot) if slot else None
            if (not row or not matches_source(row, grant.account_revision)
                    or provider.base_url != row.base_url or provider.extra_headers != {}
                    or getattr(provider, "connection_route", None) != provider_connection_route(row)
                    or not provider.api_key or not hmac.compare_digest(
                        provider.api_key.encode(),
                        _decrypt_connection_credential(settings, row).encode()
                    )):
                raise self._native_budget_error("article rerank source changed")
        else:
            rows = list(session.scalars(select(ProviderConnection).where(
                ProviderConnection.enabled.is_(True),
                ProviderConnection.provider_type == "rerank_provider",
            )))
            if (
                len(rows) != 1 or rows[0].status != "ready" or not rows[0].secret_ciphertext
                or not saved_connection_allowed("production", rows[0])
                or provider_connection_route(rows[0]).identity != quote["route"]
            ):
                raise self._native_budget_error("rerank connection changed")
        attempt = NativeTextBudgetAttempt(
            SITE_KNOWLEDGE_VECTOR_PROVIDER_ID, RERANK_MODEL, f"site-knowledge-rerank-{group}", 0,
        )
        tag = self._stable_id(json.dumps((run.site_id, query, documents, quote), sort_keys=True))
        key = self._native_key(run, attempt)
        return self._claim_input_tokens(session, run, attempt, key, tag, quote)

    def claim_media_input(
        self,
        session: Session,
        run: RunRecord,
        quote: dict[str, Any],
        digest: str,
    ) -> Callable[
        [NormalizedProviderUsage | None], AbstractContextManager[NativeTextBudgetSettlement]
    ]:
        """Single frozen media dispatch. No segment retries or separate budget."""
        provider_id = SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
        self.require_fresh_source_group(session=session, run=run, provider_ids=(provider_id,))
        attempt = NativeTextBudgetAttempt(provider_id, VL_MODEL, "native_media_pixels.v1", 0)
        tag = self._stable_id(json.dumps([run.site_id, digest, quote], sort_keys=True))
        key = self._native_key(run, attempt)
        image_probe = (
            _vl_probe(run, attempt) and (run.policy_json or {}).get("input_kind") == "image"
        )
        if run.ability_name != SITE_KNOWLEDGE_SYNC_ABILITY and not image_probe:
            return self._claim_input_tokens(session, run, attempt, key, tag, quote)

        try:
            text = cny_text_rates(quote)["price_input"]
            visual_quote = {**quote, "price_input": quote.get("price_visual")}
            visual = cny_text_rates(visual_quote)["price_input"]
        except (ValueError, OverflowError) as exc:
            raise self._native_budget_error("invalid media price") from exc
        if text is None or visual is None:
            raise self._native_budget_error("missing media price")
        text_rate, visual_rate = Decimal(str(text)), Decimal(str(visual))

        def image_cost(usage: NormalizedProviderUsage) -> CnyTextCostEstimate:
            if not isinstance(usage, MediaEmbeddingUsage):
                return CnyTextCostEstimate(None, "usage_missing")
            weighted = usage.prompt_tokens * text_rate + usage.image_tokens * visual_rate
            return CnyTextCostEstimate(float(cny_amount(weighted / 1_000_000)), "standard_rates")

        # Only the reservation assumes all tokens use the more expensive rate.
        return self._claim_input_tokens(
            session, run, attempt, key, tag, {**quote, "price_input": max(text, visual)},
            cost_for_usage=image_cost,
        )

    def _claim_input_tokens(
        self, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        key: str, tag: str, quote: dict[str, Any],
        *, cost_for_usage: Callable[[NormalizedProviderUsage], CnyTextCostEstimate] | None = None,
    ) -> Callable[
        [NormalizedProviderUsage | None], AbstractContextManager[NativeTextBudgetSettlement]
    ]:
        cap = quote["max_input_tokens"]
        upper = estimate_cny_text_cost(NormalizedProviderUsage(cap, 0, cap, 0, 0), quote).amount_cny
        if upper is None:
            raise self._native_budget_error("invalid input price")
        receipt = self._claim_native(
            session, run, attempt.provider_id, None, key, tag, lambda: upper,
        )
        if receipt.replayed:
            raise ProviderExecutionError(PROVIDER_BUDGET_DISPATCH_REPLAYED, "Already reserved")

        calculate = cost_for_usage or (lambda usage: estimate_cny_text_cost(usage, quote))

        def settle(
            usage: NormalizedProviderUsage | None,
        ) -> AbstractContextManager[NativeTextBudgetSettlement]:
            return self._native_settlement(
                session=session,
                run=run,
                attempt=attempt,
                dispatch_key=key,
                quote_tag=tag,
                claim_ids=receipt.claim_ids,
                tokens=(usage.total_input_tokens, 0) if usage else None,
                price_dispatch=lambda: (
                    calculate(usage)
                    if usage
                    else CnyTextCostEstimate(None, "usage_missing")
                ),
            )

        return settle

    def claim_native_query(
        self,
        *,
        session: Session,
        run: RunRecord,
        attempt: NativeTextBudgetAttempt,
        endpoint: str,
        amount: float,
        provider_ids: tuple[str, ...],
        unit: Literal["query", "page"] = "query",
    ) -> Callable[[bool | None], AbstractContextManager[NativeTextBudgetSettlement]]:
        """One query per run, even if a replay selects a different source."""
        self.require_fresh_source_group(session=session, run=run, provider_ids=provider_ids)
        key = self._native_key(run, attempt)
        tag = self._stable_id(json.dumps((run.site_id, endpoint, amount)))
        receipt = self._claim_native(
            session, run, attempt.provider_id, None, key, tag, lambda: amount
        )
        if receipt.replayed:
            raise ProviderExecutionError(
                PROVIDER_BUDGET_DISPATCH_REPLAYED, "Query already reserved"
            )

        def settle(billable: bool | None) -> AbstractContextManager[NativeTextBudgetSettlement]:
            return self._native_settlement(
                session=session,
                run=run,
                attempt=attempt,
                dispatch_key=key,
                quote_tag=tag,
                claim_ids=receipt.claim_ids,
                tokens=(0, 0),
                price_dispatch=lambda: CnyTextCostEstimate(
                    amount if billable else (0.0 if billable is False else None),
                    f"operator_per_{unit}"
                    if billable
                    else ("query_not_billed" if billable is False else "query_unknown"),
                ),
            )

        return settle

    def _claim_native(
        self, session: Session, run: RunRecord, provider_id: str,
        dispatch_request: ProviderExecutionRequest | None, dispatch_key: str, quote_tag: str,
        reserve_amount: Callable[[], float],
    ) -> NativeTextBudgetClaimReceipt:
        self._lock_credit_account(session, run)
        policies, warning_ratio = self.native_limits(session, (provider_id,))
        policy = policies[provider_id]
        account_class = policy["account_class"]
        daily_limit = cny_amount(policy["daily_cny"])
        monthly_limit = cny_amount(policy["monthly_cny"])
        prior = self._replay(session, dispatch_key, quote_tag=quote_tag)
        if prior is not None:
            return NativeTextBudgetClaimReceipt(*prior, warning=False, replayed=True)
        amount = reserve_amount()
        # Only budget changes belong to this savepoint, not the outer run transaction.
        with session.begin_nested():
            claim_ids, warning = self._reserve_new_dispatch(
                session=session, run=run, dispatch_key=dispatch_key, provider_id=provider_id,
                account_class=account_class, daily_limit=daily_limit, monthly_limit=monthly_limit,
                estimated_cost=cny_amount(amount),
                warning_ratio=warning_ratio,
                quote_tag=quote_tag,
            )
        return NativeTextBudgetClaimReceipt(
            claim_ids, amount, warning, dispatch_request=dispatch_request,
        )

    def _replay(
        self, session: Session, dispatch_key: str, *, quote_tag: str,
    ) -> tuple[tuple[str, ...], float] | None:
        self._lock_dispatch(session, dispatch_key)
        # Read after serialization: the winner may have used a different UTC period.
        prior = list(session.execute(
            select(ProviderBudgetClaim, ProviderBudgetCounter.unit)
            .outerjoin(
                ProviderBudgetCounter,
                ProviderBudgetCounter.scope_key == ProviderBudgetClaim.scope_key,
            )
            .where(ProviderBudgetClaim.dispatch_key.in_(
                (f"{dispatch_key}:day", f"{dispatch_key}:month"),
            ))
            .order_by(ProviderBudgetClaim.period_kind)
            .execution_options(populate_existing=True)
        ))
        if not prior:
            return None
        for claim, counter_unit in prior:
            self._require_cny(claim.unit)
            if counter_unit is not None:
                self._require_cny(counter_unit)
        if (
            len(prior) != 2 or any(
                counter_unit is None
                or claim.claim_id != self._claim_id(dispatch_key, period, quote_tag)
                for (claim, counter_unit), period in zip(prior, ("day", "month"), strict=True)
            )
        ):
            raise self._native_budget_error("CNY replay does not match the two frozen claims")
        return tuple(claim.claim_id for claim, _ in prior), max(
            float(claim.reserved_cost) for claim, _ in prior
        )

    def _reserve_new_dispatch(
        self,
        *,
        session: Session,
        run: RunRecord,
        dispatch_key: str,
        provider_id: str,
        account_class: str,
        daily_limit: Decimal,
        monthly_limit: Decimal,
        estimated_cost: Decimal,
        warning_ratio: float,
        quote_tag: str = "",
    ) -> tuple[tuple[str, ...], bool]:
        account_provider_id = budget_account_provider_id(provider_id)
        indexing = (provider_id == SITE_KNOWLEDGE_VECTOR_PROVIDER_ID
                    and run.ability_name == SITE_KNOWLEDGE_SYNC_ABILITY)
        if indexing:
            self._lock_dispatch(session, "site-knowledge-index-budget.v1")
        # The wait may span a UTC or subscription boundary. Sample admission once.
        now = self.now_factory().astimezone(UTC)
        periods = self._periods(now)

        proposed: list[tuple[ProviderBudgetCounter, Decimal, Decimal]] = []
        for (period_kind, period_start, period_end), limit in zip(
            periods, (daily_limit, monthly_limit), strict=True,
        ):
            if limit <= 0:
                continue
            scope_key = self._scope_key(
                provider_id=account_provider_id,
                account_class=account_class,
                period_kind=period_kind,
                period_start=period_start,
            )
            self._ensure_counter(
                session,
                scope_key=scope_key,
                provider_id=account_provider_id,
                account_class=account_class,
                period_kind=period_kind,
                period_start=period_start,
                period_end=period_end,
                limit=float(limit),
            )
            counter = session.scalar(
                select(ProviderBudgetCounter)
                .where(ProviderBudgetCounter.scope_key == scope_key)
                .with_for_update(of=ProviderBudgetCounter)
                .execution_options(populate_existing=True)
            )
            if counter is None:
                raise ProviderExecutionError(
                    "provider.budget_configuration_missing",
                    "provider spend budget counter could not be initialized",
                    retryable=False,
                )
            self._require_cny(counter.unit)
            next_total = cny_amount(counter.reserved_cost) + estimated_cost
            proposed.append((counter, next_total, limit))

        if any(total > limit for _, total, limit in proposed):
            raise ProviderExecutionError(
                "provider.budget_exceeded",
                f"provider spend budget exhausted for {account_provider_id}",
                retryable=False,
            )

        warning = False
        claim_ids: list[str] = []
        for counter, total, limit in proposed:
            # Policy edits apply to the current period without resetting usage.
            counter.limit_cost = float(limit)
            counter.reserved_cost = self._store_cny(total)
            period_warning = total >= Decimal(str(warning_ratio)) * limit
            warning = warning or period_warning
            if period_warning:
                counter.warning_emitted = True
            claim_id = self._claim_id(dispatch_key, counter.period_kind, quote_tag)
            session.add(
                ProviderBudgetClaim(
                    claim_id=claim_id,
                    dispatch_key=f"{dispatch_key}:{counter.period_kind}",
                    scope_key=counter.scope_key,
                    run_id=run.run_id,
                    account_id=run.account_id,
                    provider_id=provider_id,
                    account_class=account_class,
                    period_kind=counter.period_kind,
                    unit=_CNY,
                    reserved_cost=float(estimated_cost),
                    actual_cost=None,
                    status="claimed",
                )
            )
            claim_ids.append(claim_id)
        if warning:
            # The existing logging/alert pipeline can consume this structured
            # state without introducing a second notification channel.
            import logging

            logging.getLogger(__name__).warning(
                "provider spend budget reached warning threshold provider=%s account_class=%s",
                account_provider_id,
                account_class,
            )
        session.flush()
        if indexing:
            day = session.get(ProviderBudgetClaim, self._claim_id(dispatch_key, "day", quote_tag))
            if day is None:
                raise self._native_budget_error("missing index reservation")
            attribute_index_claim(session, run, day, estimated_cost, now)
        return tuple(claim_ids), warning

    @contextmanager
    def native_text_settlement(
        self, *, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        claim_ids: tuple[str, ...], usage: NormalizedProviderUsage | None,
        endpoint_variant: str | None = None,
        dispatch_request: ProviderExecutionRequest | None = None, dispatched: bool = True,
    ) -> Iterator[NativeTextBudgetSettlement]:
        """Hold the attempt and its original periods through local result metering."""
        dispatch_key, quote, quote_tag, endpoint = self._native_identity(run, attempt)
        if dispatched and endpoint_variant != endpoint:
            raise self._native_budget_error("CNY result does not match the frozen text protocol")

        def price_dispatch() -> CnyTextCostEstimate:
            # A replay can return an existing result, but cannot create the first one.
            if (
                not isinstance(dispatch_request, ProviderExecutionRequest)
                or dispatch_request.skip_legacy_text_cost is not True
                or type(dispatch_request.retry_count) is not int
                or (
                    dispatch_request.run_id, dispatch_request.site_id,
                    dispatch_request.execution_kind, dispatch_request.endpoint_variant,
                    dispatch_request.model_id, dispatch_request.instance_id,
                    dispatch_request.retry_count,
                ) != (run.run_id, run.site_id, "text", endpoint,
                      attempt.model_id, attempt.instance_id, attempt.retry_count)
            ):
                raise self._native_budget_error(
                    "CNY result requires a fresh matching dispatch request",
                )
            if usage is not None and not usage.is_complete():
                raise self._native_budget_error("invalid normalized CNY usage")
            estimate = (estimate_cny_text_cost(usage, quote) if usage is not None
                        else CnyTextCostEstimate(None, "usage_missing"))
            if estimate.mode == "invalid_quote":
                raise self._native_budget_error(
                    "actual CNY cost exceeds exact storage capacity",
                )
            return estimate

        with self._native_settlement(
            session=session, run=run, attempt=attempt, dispatch_key=dispatch_key,
            quote_tag=quote_tag, claim_ids=claim_ids,
            tokens=(usage.total_input_tokens, usage.output_tokens) if usage else None,
            price_dispatch=price_dispatch if dispatched else None,
        ) as settlement:
            yield settlement

    @contextmanager
    def native_image_settlement(
        self, *, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        receipt: NativeTextBudgetClaimReceipt,
        outcome: ProviderExecutionResult | ProviderExecutionError,
    ) -> Iterator[NativeTextBudgetSettlement]:
        # An already dispatched attempt settles at its original quote, even after route rotation.
        tag, amount = self._image_identity(run, attempt)

        def price_dispatch() -> CnyTextCostEstimate:
            request = receipt.dispatch_request
            if (
                receipt.replayed or request is None or receipt.estimated_cost_cny != amount
                or type(request.retry_count) is not int
                or request.profile_id != run.profile_id or request.ability_name != run.ability_name
                or (request.run_id, request.site_id, request.execution_kind,
                    request.endpoint_variant, request.model_id, request.instance_id,
                    request.retry_count)
                != (run.run_id, run.site_id, run.execution_kind, "image_generations",
                    attempt.model_id, attempt.instance_id, attempt.retry_count)
            ):
                raise self._native_budget_error("image settlement requires a fresh matching claim")

            if isinstance(outcome, ProviderExecutionError):
                return CnyTextCostEstimate(None, "usage_missing")
            if not outcome.confirms_single_image(amount):
                raise self._native_budget_error("unconfirmed image result cannot settle as success")
            return CnyTextCostEstimate(amount, "operator_per_image")

        with self._native_settlement(
            session=session, run=run, attempt=attempt, dispatch_key=self._native_key(run, attempt),
            quote_tag=tag, claim_ids=receipt.claim_ids,
            tokens=(0, 0), price_dispatch=price_dispatch,
        ) as settlement:
            yield settlement

    @contextmanager
    def _native_settlement(
        self, *, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        dispatch_key: str, quote_tag: str, claim_ids: tuple[str, ...],
        tokens: tuple[int, int] | None,
        price_dispatch: Callable[[], CnyTextCostEstimate] | None,
    ) -> Iterator[NativeTextBudgetSettlement]:
        """Lock both periods and bind one live meter; never price a replay or release."""
        dispatched = price_dispatch is not None
        expected = tuple(self._claim_id(dispatch_key, period, quote_tag)
                         for period in ("day", "month"))
        if len(claim_ids) != 2 or set(claim_ids) != set(expected):
            raise self._native_budget_error(
                "CNY settlement requires the two claims for this attempt",
            )
        if not dispatched and tokens is not None:
            raise ValueError("a CNY attempt with reported usage cannot be released")
        self._lock_credit_account(session, run)
        self._lock_dispatch(session, dispatch_key)
        # Begin the write transaction before the savepoint on SQLite. As in
        # admission, an outer failure receipt must not commit partial changes.
        with session.begin_nested() as transaction:
            counters, claims = self._lock_claims(session, expected)
            status = self._validate_native_pair(run, attempt, dispatch_key, counters, claims)
            terminal = "reconciled" if dispatched else "released"
            if status == terminal:
                yield NativeTextBudgetSettlement(expected[0], None, replayed=True)
                return
            if status != "claimed":
                raise self._native_budget_error("CNY attempt already has a different disposition")
            estimate = price_dispatch() if price_dispatch is not None else None
            self._apply_settlement(
                counters, claims,
                amount=estimate.amount_cny if estimate is not None else 0.0,
                status=terminal,
            )
            session.flush()
            settlement = NativeTextBudgetSettlement(expected[0], estimate, replayed=False)
            consumed = False
            if dispatched:
                identity = (
                    run.run_id, attempt.provider_id, attempt.model_id, attempt.instance_id,
                    attempt.retry_count, *(tokens or (0, 0)),
                )

                def consume(
                    proof: NativeTextBudgetSettlement, db: Session, call: ProviderCallRecord,
                ) -> None:
                    nonlocal consumed
                    if (
                        consumed or proof is not settlement or db is not session
                        or db.get_nested_transaction() is not transaction
                        or not transaction.is_active
                        or (call.run_id, call.provider_id, call.model_id,
                            call.instance_id, call.retry_count, call.tokens_in, call.tokens_out,
                        ) != identity
                    ):
                        raise ValueError(
                            "native CNY metering requires the original unused settlement",
                        )
                    consumed = True

                object.__setattr__(settlement, "_consume", consume)
            try:
                yield settlement
                # A connection test has no persisted customer run or commercial ledger.
                if (
                    dispatched
                    and not consumed
                    and not (
                        estimate is not None
                        and inspect(run).transient
                        and (
                            (estimate.mode in QUERY_COST_MODES
                             and run.profile_id == "admin.web_search_probe"
                             and run.site_id == "admin_provider_connection_test"
                             and run.execution_kind == "web_search")
                            or (estimate.mode not in QUERY_COST_MODES
                                and (_admin_probe(run) or _vl_probe(run, attempt)))
                            or (estimate.mode not in QUERY_COST_MODES
                                and run.account_id is None and run.subscription_id is None
                                and run.profile_id == run.ability_name == "admin.model-test"
                                and run.site_id == "admin-model-test"
                                and run.execution_kind == "text"
                                and run.run_id.startswith("model_test_")
                                and (run.policy_json or {}).get("admin_model_test") is True)
                        )
                    )
                ):
                    raise ValueError("native CNY settlement completed without call metering")
            finally:
                object.__setattr__(settlement, "_consume", None)

    def release_native_text_before_dispatch(
        self, *, session: Session, run: RunRecord, attempt: NativeTextBudgetAttempt,
        claim_ids: tuple[str, ...],
    ) -> None:
        """Use only when the caller can prove there was no dispatch, not on timeout."""
        tag = (self._image_identity(run, attempt)[0] if run.execution_kind == "image_generation"
               else self._native_identity(run, attempt)[2])
        with self._native_settlement(
            session=session, run=run, attempt=attempt, claim_ids=claim_ids,
            dispatch_key=self._native_key(run, attempt), quote_tag=tag, tokens=None,
            price_dispatch=None,
        ):
            pass

    @staticmethod
    def _lock_claims(
        session: Session, claim_ids: tuple[str, ...],
    ) -> tuple[dict[str, ProviderBudgetCounter], list[ProviderBudgetClaim]]:
        # Match reservation's order: lock all counters (day then month, stable
        # scope order) before any claim. The scope lookup itself is non-locking.
        claim_filter = ProviderBudgetClaim.claim_id.in_(claim_ids)
        counters = {
            row.scope_key: row
            for row in session.scalars(
                select(ProviderBudgetCounter)
                .where(ProviderBudgetCounter.scope_key.in_(
                    select(ProviderBudgetClaim.scope_key).where(claim_filter)
                ))
                .order_by(ProviderBudgetCounter.period_kind, ProviderBudgetCounter.scope_key)
                .with_for_update(of=ProviderBudgetCounter)
                .execution_options(populate_existing=True)
            )
        }
        claims = list(session.scalars(
            select(ProviderBudgetClaim)
            .where(claim_filter)
            .order_by(
                ProviderBudgetClaim.period_kind, ProviderBudgetClaim.scope_key,
                ProviderBudgetClaim.claim_id,
            )
            .with_for_update(of=ProviderBudgetClaim)
            .execution_options(populate_existing=True)
        ))
        return counters, claims

    def _validate_native_pair(
        self, run: RunRecord, attempt: NativeTextBudgetAttempt, dispatch_key: str,
        counters: dict[str, ProviderBudgetCounter], claims: list[ProviderBudgetClaim],
    ) -> str:
        def invalid() -> ProviderExecutionError:
            return self._native_budget_error("incomplete or inconsistent CNY budget evidence")

        if len(counters) != 2 or [row.period_kind for row in claims] != ["day", "month"]:
            raise invalid()
        day, month = claims
        if (
            day.status != month.status or day.reserved_cost != month.reserved_cost
            or day.actual_cost != month.actual_cost or day.account_class != month.account_class
            or (day.status == "claimed" and day.actual_cost is not None)
            or (day.status == "released" and day.actual_cost != 0.0)
        ):
            raise invalid()
        starts = []
        for claim in claims:
            counter = counters.get(claim.scope_key)
            if counter is None or (
                claim.unit != _CNY or counter.unit != _CNY
                or claim.dispatch_key != f"{dispatch_key}:{claim.period_kind}"
                or (claim.run_id, claim.account_id) != (run.run_id, run.account_id)
                or claim.provider_id != attempt.provider_id
                or counter.provider_id != budget_account_provider_id(claim.provider_id)
                or counter.account_class != claim.account_class
                or counter.period_kind != claim.period_kind
            ):
                raise invalid()
            start = counter.period_start_at
            start = start.astimezone(UTC) if start.tzinfo else start.replace(tzinfo=UTC)
            starts.append(start)
            if start != start.replace(hour=0, minute=0, second=0, microsecond=0) or (
                self._scope_key(provider_id=counter.provider_id, account_class=claim.account_class,
                                period_kind=claim.period_kind, period_start=start)
                != claim.scope_key
            ):
                raise invalid()
        if starts[0].replace(day=1) != starts[1]:
            raise invalid()
        return day.status

    def _apply_settlement(
        self, counters: dict[str, ProviderBudgetCounter], claims: list[ProviderBudgetClaim],
        *, amount: float | None, status: str = "reconciled",
    ) -> None:
        # Reject the entire unit mismatch before applying either period's delta.
        rows: list[ProviderBudgetClaim | ProviderBudgetCounter] = [*counters.values(), *claims]
        for row in rows:
            self._require_cny(row.unit)
        now = self.now_factory().astimezone(UTC)
        for claim in claims:
            if claim.status == "reconciled":
                continue
            counter = counters.get(claim.scope_key)
            if counter is None:
                raise self._native_budget_error("missing CNY budget counter")
            occupied = cny_amount(counter.reserved_cost)
            reserved = cny_amount(claim.reserved_cost)
            if occupied < reserved:
                raise self._native_budget_error(
                    "CNY budget no longer holds the reserved amount",
                )
            if amount is not None:
                # No policy cap here: measured spend may exceed its estimate and limits.
                total = occupied - reserved + cny_amount(amount)
                counter.reserved_cost = self._store_cny(total)
            claim.actual_cost = amount
            claim.status = status
            claim.reconciled_at = now

    @staticmethod
    def _periods(now: datetime) -> tuple[tuple[str, datetime, datetime], ...]:
        day = datetime(now.year, now.month, now.day, tzinfo=UTC)
        month = day.replace(day=1)
        next_month = (
            month.replace(year=month.year + 1, month=1)
            if month.month == 12
            else month.replace(month=month.month + 1)
        )
        return ("day", day, day + timedelta(days=1)), ("month", month, next_month)

    def admin_projection(self, *, session: Session) -> dict[str, Any]:
        row = session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET)
        raw_config = row.config_json if row is not None else {}
        config = raw_config if isinstance(raw_config, dict) else {}
        enabled = bool(row is not None and row.enabled)
        now = self.now_factory().astimezone(UTC)
        periods = self._periods(now)
        connections = list(
            session.scalars(
                select(ProviderConnection).order_by(
                    ProviderConnection.connection_id,
                )
            )
        )
        # Retired connection values can explain a missing configuration, not supply a CNY limit.
        retired_cny_ids = {
            self.connection_budget_id(connection)
            for connection in connections
            if connection.enabled
            and connection.source_role in EXECUTION_PROVIDER_SOURCE_ROLES
            and any(map(has_cny_budget_marker, self._stored_connection_budget_sources(connection)))
        }

        raw_providers = config.get("providers")
        providers = raw_providers if isinstance(raw_providers, dict) else {}
        saved_ids = {budget_account_provider_id(key) for key in providers}
        provider_ids = saved_ids | {
            self.connection_budget_id(connection) for connection in connections
        }
        active_ids = {
            self.connection_budget_id(connection)
            for connection in connections if connection.enabled
        }
        counters = list(
            session.scalars(
                select(ProviderBudgetCounter).where(
                    or_(
                        and_(
                            ProviderBudgetCounter.period_start_at <= now,
                            ProviderBudgetCounter.period_end_at > now,
                        ),
                        *(
                            ProviderBudgetCounter.scope_key.like(
                                f"cny:%:{kind}:{start.isoformat()}"
                            )
                            for kind, start, _ in periods
                        ),
                    )
                )
            )
        )
        by_provider: dict[str, list[ProviderBudgetCounter]] = {}
        for entry in counters:
            by_provider.setdefault(entry.provider_id, []).append(entry)
        by_scope = {counter.scope_key: counter for counter in counters}
        cny_counters = {
            r.provider_id
            for r in counters
            if r.scope_key.startswith("cny:")
            and any(
                r.scope_key.endswith(f":{kind}:{start.isoformat()}") for kind, start, _ in periods
            )
        }
        provider_ids.update(cny_counters)
        warning_ratio = self.warning_ratio(config)
        items: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = []
        missing_ids: set[str] = set()
        malformed_container = invalid_native_budget_container(raw_config) and (
            bool(cny_counters or retired_cny_ids) or has_cny_budget_marker(raw_config)
        )
        if malformed_container:
            issues.append({"provider_id": None, "unit": _CNY, "status": "invalid_config"})

        def issue(provider_id: str, unit: str | None, status: str) -> None:
            missing_ids.add(provider_id)
            issues.append({"provider_id": provider_id, "unit": unit, "status": status})

        for provider_id in sorted(provider_ids) if not malformed_container else ():
            saved = providers.get(provider_id)
            native = cny_budget_policy_view(saved)
            if native is not None:
                if native["status"] != "ready":
                    issue(provider_id, native["unit"], native["status"])
                    continue
                if not enabled:
                    continue
                policy, unit = native, _CNY
            elif provider_id in retired_cny_ids or provider_id in cny_counters:
                status = "missing_config"
                if provider_id in providers:
                    status = "shadowed_cny" if isinstance(saved, dict) and (
                        "daily_usd" in saved or "monthly_usd" in saved
                    ) else "invalid_config"
                issue(provider_id, _CNY, status)
                continue
            else:
                if provider_id in active_ids or provider_id in saved_ids:
                    missing_ids.add(provider_id)
                continue
            account_class = policy["account_class"]
            for kind, start, end in periods:
                limit = cny_amount(policy["daily_cny" if kind == "day" else "monthly_cny"])
                scoped = by_provider.get(provider_id, [])
                scope = self._scope_key(
                    provider_id=provider_id,
                    account_class=account_class,
                    period_kind=kind,
                    period_start=start,
                )
                same_period = [
                    r
                    for r in scoped
                    if r.unit == _CNY
                    and r.period_kind == kind
                    and r.account_class == account_class
                ]
                counter = by_scope.get(scope)
                if (counter is None and same_period) or (
                    counter is not None
                    and (
                        (
                            counter.provider_id,
                            counter.unit,
                            counter.account_class,
                            counter.period_kind,
                        )
                        != (provider_id, unit, account_class, kind)
                        or self._budget_utc(counter.period_start_at) != start
                        or self._budget_utc(counter.period_end_at) != end
                    )
                ):
                    issue(provider_id, unit, "invalid_counter")
                    continue
                try:
                    reserved_cny = cny_amount(
                        counter.reserved_cost if counter is not None else 0
                    )
                    ratio = float(reserved_cny / limit)
                    remaining = float(limit - reserved_cny)
                    reserved = float(reserved_cny)
                except (InvalidOperation, ValueError):
                    issue(provider_id, unit, "invalid_counter")
                    continue
                digits = CNY_AMOUNT_DECIMAL_PLACES
                totals = {
                    "limit_cost": round(float(limit), digits),
                    "reserved_cost": round(float(reserved), digits),
                    "remaining_cost": round(max(0.0, remaining), digits),
                }
                items.append(
                    {
                        "provider_id": provider_id,
                        "account_class": account_class,
                        "period_kind": kind,
                        "period_start_at": start.isoformat(),
                        "period_end_at": end.isoformat(),
                        "unit": unit,
                        **{f"{name}_{unit.lower()}": val for name, val in totals.items()},
                        "utilization_ratio": round(ratio, 6),
                        "warning": enabled and ratio >= warning_ratio,
                        "exceeded": enabled and ratio >= 1,
                    }
                )
        status = "disabled" if not enabled else "ok"
        if enabled:
            if missing_ids or issues:
                status = "missing_config"
            if any(item["exceeded"] for item in items):
                status = "exceeded"
            elif any(item["warning"] for item in items) and status == "ok":
                status = "warning"
        return {
            "status": status,
            "warning_ratio": warning_ratio,
            "configured_provider_count": len(saved_ids & providers.keys()),
            "missing_provider_ids": sorted(missing_ids),
            "configuration_issues": issues,
            "items": items,
            "connections": [
                {
                    "provider_id": self.connection_budget_id(connection),
                    "connection_id": connection.connection_id,
                    "display_name": connection.display_name,
                    "enabled": bool(connection.enabled),
                    "budget_selectable": connection.source_role in EXECUTION_PROVIDER_SOURCE_ROLES,
                }
                for connection in connections
            ],
            "generated_at": now.isoformat(),
            "period_timezone": "UTC",
        }

    @staticmethod
    def _budget_utc(value: datetime) -> datetime:
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)

    @staticmethod
    def connection_budget_id(connection: ProviderConnection) -> str:
        config = connection.config_json if isinstance(connection.config_json, dict) else {}
        provider_id = connection_runtime_provider_id(connection.connection_id, config)
        return budget_account_provider_id(provider_id)

    @staticmethod
    def _connection_budget_sources(metadata: object, config: object) -> tuple[object, ...]:
        # Distinguish a missing override from an explicitly damaged value.
        return tuple(
            value[CONNECTION_SPEND_BUDGET] for value in (metadata, config)
            if isinstance(value, dict) and CONNECTION_SPEND_BUDGET in value
        )

    @classmethod
    def _stored_connection_budget_sources(
        cls, connection: ProviderConnection | None,
    ) -> tuple[object, ...]:
        if connection is None:
            return ()
        return cls._connection_budget_sources(connection.metadata_json, connection.config_json)

    def lock_budget_settings_row(self, session: Session) -> tuple[ServiceSetting | None, bool]:
        begin_sqlite_write(session)

        def locked_row() -> ServiceSetting | None:
            return session.get(
                ServiceSetting,
                SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                with_for_update=True,
                populate_existing=True,
            )

        row = locked_row()
        created = row is None
        if row is None and session.get_bind().dialect.name == "postgresql":
            # FOR UPDATE cannot lock a missing row. Serialize initial inserts on
            # the existing primary key, then re-read whoever won before checking.
            created = session.scalar(
                postgres_insert(ServiceSetting)
                .values(
                    setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
                    setting_kind="runtime",
                    enabled=False,
                    config_json={},
                    status="missing_config",
                )
                .on_conflict_do_nothing(index_elements=[ServiceSetting.setting_id])
                .returning(ServiceSetting.setting_id)
            ) is not None
            row = locked_row()
        return row, created

    @staticmethod
    def _require_cny(unit: str) -> None:
        if unit != _CNY:
            raise ProviderExecutionError(
                "provider.budget_configuration_missing",
                "CNY Provider budget cannot use a non-CNY record",
                retryable=False,
            )

    @staticmethod
    def _lock_credit_account(session: Session, run: RunRecord) -> None:
        # Admission may already own this row. In a new transaction acquire it
        # before dispatch and period locks, never first inside usage recording.
        if run.account_id:
            CommercialCreditRepository(session).lock_runtime_credit_account(run.account_id)

    def _lock_dispatch(self, session: Session, dispatch_key: str) -> None:
        if session.get_bind().dialect.name == "postgresql":
            material = build_postgres_advisory_lock_material(
                "provider-budget-dispatch.v1", dispatch_key,
            )
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:material, 0))"),
                {"material": material},
            )
        else:
            begin_sqlite_write(session)

    @staticmethod
    def _ensure_counter(
        session: Session,
        *,
        scope_key: str,
        provider_id: str,
        account_class: str,
        period_kind: str,
        period_start: datetime,
        period_end: datetime,
        limit: float,
    ) -> None:
        values = {
            "scope_key": scope_key,
            "provider_id": provider_id,
            "account_class": account_class,
            "period_kind": period_kind,
            "period_start_at": period_start,
            "period_end_at": period_end,
            "unit": _CNY,
            "limit_cost": limit,
            "reserved_cost": 0.0,
            "warning_emitted": False,
        }
        dialect = session.bind.dialect.name if session.bind is not None else ""
        statement = (
            postgres_insert(ProviderBudgetCounter).values(**values)
            if dialect == "postgresql"
            else sqlite_insert(ProviderBudgetCounter).values(**values)
        ).on_conflict_do_nothing(index_elements=[ProviderBudgetCounter.scope_key])
        session.execute(statement)

    @staticmethod
    def _normalize_native_request(
        request: ProviderExecutionRequest,
    ) -> tuple[ProviderExecutionRequest, int]:
        """Return one bounded request shape for context, reservation and provider wire use."""
        payload = dict(request.input_payload)
        params = payload.get("params")
        if isinstance(params, dict):
            params = dict(params)
            payload["params"] = params
        else:
            params = {}
        policy = dict(request.policy)
        output_tokens: int | None = None
        if request.endpoint_variant != "responses":
            raise ProviderBudgetService._native_budget_error(
                "CNY text requests require the Responses protocol"
            )
        for options in (payload, params, policy):
            # Arbitrary wire extras can override the only trusted bound.
            if options.get("extra") not in (None, {}) or (
                "n" in options and (type(options["n"]) is not int or options["n"] != 1)
            ):
                raise ProviderBudgetService._native_budget_error("unbounded CNY text options")
            for key in OUTPUT_TOKEN_LIMIT_KEYS:
                if key not in options:
                    continue
                value = options.pop(key)
                if type(value) is not int or not 1 <= value <= 2_147_483_647:
                    raise ProviderBudgetService._native_budget_error("invalid CNY text options")
                if output_tokens is not None and output_tokens != value:
                    raise ProviderBudgetService._native_budget_error("conflicting CNY text options")
                output_tokens = value
        if output_tokens is None:
            output_tokens = DEFAULT_OUTPUT_TOKEN_BUDGET
        payload["max_output_tokens"] = output_tokens
        return replace(
            request, input_payload=payload, policy=policy, skip_legacy_text_cost=True,
        ), output_tokens

    @staticmethod
    def _native_budget_error(message: str) -> ProviderExecutionError:
        return ProviderExecutionError(
            "provider.budget_configuration_missing", message, retryable=False,
        )

    def _store_cny(self, amount: Decimal) -> float:
        try:
            return float(cny_amount(amount))
        except (InvalidOperation, ValueError):
            raise self._native_budget_error("CNY budget total cannot be stored exactly") from None

    def _native_route(
        self, execution_kind: str, policy: dict[str, object], attempt: NativeTextBudgetAttempt,
    ) -> tuple[dict[str, object], dict[str, float | None], str, str]:
        route = (attempt.provider_id, attempt.model_id, attempt.instance_id)
        if (
            execution_kind != "text" or not all(route)
            or type(attempt.retry_count) is not int or not 0 <= attempt.retry_count <= 2_147_483_647
        ):
            raise self._native_budget_error("CNY attempt requires a complete route and retry")
        saved = policy.get("routing_candidates")
        snapshots = [
            item for item in (saved if isinstance(saved, list) else [])
            if isinstance(item, dict) and item.get("instance_id") == attempt.instance_id
        ]
        if len(snapshots) != 1 or (
            snapshots[0].get("provider_id"), snapshots[0].get("model_id"),
        ) != route[:2]:
            raise self._native_budget_error("CNY attempt requires a matching frozen text candidate")
        snapshot = snapshots[0]
        endpoint = snapshot.get("endpoint_variant")
        frozen = policy.get(FROZEN_TEXT_ROUTES)
        proof = frozen.get(attempt.instance_id) if isinstance(frozen, dict) else None
        if (
            endpoint != "responses"
            or not isinstance(proof, str) or re.fullmatch(r"[0-9a-f]{64}", proof) is None
        ):
            raise self._native_budget_error("CNY attempt requires a frozen text protocol and route")
        quote = read_text_price_cny(snapshot)
        try:
            if quote is None or quote.get("route_fingerprint") != proof:
                raise ValueError("missing or mismatched snapshot")
            rates = cny_text_rates(quote)
            if rates["price_input"] is None or rates["price_output"] is None:
                raise ValueError("partial snapshot")
        except (InvalidOperation, OverflowError, ValueError):
            raise self._native_budget_error("missing or invalid frozen CNY text quote") from None
        return quote, rates, endpoint, proof

    def _native_identity(
        self, run: RunRecord, attempt: NativeTextBudgetAttempt,
    ) -> tuple[str, dict[str, object], str, str]:
        policy = run.policy_json if isinstance(run.policy_json, dict) else {}
        kind = run.execution_kind
        key = self._native_key(run, attempt)
        if kind in ("image_generation", "image_source"):
            # The parent image/query keeps its own route and receipt.
            prompt = policy.get(IMAGE_PROMPT_ROUTE)
            if not isinstance(prompt, dict):
                raise self._native_budget_error("missing frozen image prompt route")
            policy = prompt
            kind = "text"
            key = f"prompt:{key}"
        quote, rates, endpoint, proof = self._native_route(kind, policy, attempt)
        quote_tag = self._stable_id(json.dumps(
            {
                "rates": rates, "source": quote["source"], "revision": quote["revision"],
                "unit": quote["unit"], "endpoint": endpoint, "route": proof,
            },
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ))
        # Keep the attempt key fixed: changed route evidence is a conflict, not a second permit.
        return key, quote, quote_tag, endpoint

    def _native_key(self, run: RunRecord, attempt: NativeTextBudgetAttempt) -> str:
        identity = json.dumps((
            run.run_id, attempt.provider_id, attempt.model_id, attempt.instance_id,
            attempt.retry_count,
        ), ensure_ascii=False, separators=(",", ":"))
        return f"cny:{self._stable_id(identity)}"

    def _claim_id(self, dispatch_key: str, period: str, quote_tag: str = "") -> str:
        tag = f":{quote_tag}" if quote_tag else ""
        return f"pclaim_{self._stable_id(f'{dispatch_key}:{period}{tag}')}"

    @staticmethod
    def _scope_key(
        *,
        provider_id: str,
        account_class: str,
        period_kind: str,
        period_start: datetime,
    ) -> str:
        return f"cny:{provider_id}:{account_class}:{period_kind}:{period_start.isoformat()}"

    @staticmethod
    def _dispatch_key(
        run: RunRecord,
        provider_id: str,
        model_id: str,
        retry_count: int,
        budget_attempt_id: str = "",
    ) -> str:
        base = f"{run.run_id}:{provider_id}:{model_id}:{retry_count}"
        suffix = str(budget_attempt_id or "").strip()
        combined = f"{base}:{suffix}" if suffix else base
        if not suffix and len(base) <= 249:
            return base
        # Claims append :day/:month; hash the complete identity before storage
        # whenever the legacy combination or an attempt suffix could overflow.
        return f"pb-{ProviderBudgetService._stable_id(combined)}"

    @staticmethod
    def _stable_id(value: str) -> str:
        import hashlib

        return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def warning_ratio(config: dict[str, Any]) -> float:
        try:
            return min(1.0, max(0.01, float(config.get("warning_ratio") or DEFAULT_WARNING_RATIO)))
        except (TypeError, ValueError):
            return DEFAULT_WARNING_RATIO
