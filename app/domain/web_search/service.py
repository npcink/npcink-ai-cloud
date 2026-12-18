from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.registry import execution_connections_by_provider
from app.core.config import Settings
from app.core.models import ProviderConnection
from app.core.secrets import decrypt_provider_connection_secret
from app.domain.agent_workflow_metadata import (
    WEB_SEARCH_EVIDENCE_WORKFLOW_ID,
    get_workflow_metadata,
    metadata_projection_tokens,
)
from app.domain.commercial.currency import source_query_price
from app.domain.provider_connections.admission import saved_connection_allowed
from app.domain.provider_response import provider_result_url, response_too_large
from app.domain.runtime.provider_budget import (
    NativeTextBudgetAttempt,
    NativeTextBudgetSettlement,
    ProviderBudgetService,
)
from app.domain.web_search.contracts import (
    ATOMIC_OUTPUT_CONTRACTS,
    GROUNDED_ANSWER_CONTRACT,
    SEARCH_EVIDENCE_PACK_CONTRACT,
    SOURCE_EVIDENCE_CONTRACT,
    SOURCE_EXTRACTION_PREVIEW_CONTRACT,
    TOPIC_CANDIDATE_CONTRACT,
    WEB_SEARCH_ABILITY,
    WEB_SEARCH_CONTRACT,
    ZHIHU_SOURCES,
    WebSearchContractViolation,
    coerce_positive_int,
    validate_web_search_runtime_contract,
)
from app.domain.web_search.deepseek import fetch_request, parse_fetch, parse_search, search_request

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.core.models import RunRecord
    from app.domain.runtime.provider_execution import ProviderBudgetGuard

MAX_RESULT_TITLE_CHARS = 220
MAX_RESULT_SNIPPET_CHARS = 600
MAX_DOMAIN_FILTERS = 10
MAX_PROVIDER_RESPONSE_BYTES = 2_000_000
MAX_READER_RESPONSE_BYTES = 500_000
_NETWORK_PHASES: dict[type[httpx.HTTPError], str] = {
    httpx.ConnectError: "connect",
    httpx.ReadError: "read",
    httpx.RemoteProtocolError: "remote_protocol",
}
SEARCH_ORIGINS = {"deepseek_search": "https://api.deepseek.com", "zhihu": "https://developer.zhihu.com"}


def deepseek_account(
    rows: Iterable[ProviderConnection], environment: str,
) -> ProviderConnection | None:
    """Only the single admitted official model account can sign Search and Fetch."""
    owners = execution_connections_by_provider(rows).get("deepseek", [])
    if len(owners) != 1:
        return None
    owner = owners[0]
    config = owner.config_json or {}
    if (
        owner.provider_type != "openai_compatible"
        or config.get("kind", owner.provider_type) != owner.provider_type
        or config.get("secretless") or not owner.secret_ciphertext
        or not saved_connection_allowed(environment, owner)
    ):
        return None
    return owner


@dataclass(slots=True)
class WebSearchProviderUsage:
    provider_id: str
    model_id: str
    instance_id: str
    region: str
    latency_ms: int
    cost: float = 0.0
    error_code: str | None = None


@dataclass(slots=True)
class WebSearchExecutionResult:
    result_json: dict[str, Any]
    usage: WebSearchProviderUsage


class WebSearchProviderError(RuntimeError):
    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        usage: WebSearchProviderUsage | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.usage = usage


class WebSearchService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(
        self,
        *,
        site_id: str,
        ability_name: str,
        contract_version: str,
        input_payload: dict[str, Any],
        run_id: str,
        probe_connection_id: str | None = None,
        record: Callable[[WebSearchProviderUsage, NativeTextBudgetSettlement, dict[str, Any]], None]
        | None = None,
        budget_guard: ProviderBudgetGuard | None = None,
        budget_session: Session | None = None,
        budget_run: RunRecord | None = None,
    ) -> WebSearchExecutionResult:
        resolved = validate_web_search_runtime_contract(
            ability_name=ability_name,
            contract_version=contract_version,
            input_payload=input_payload,
        )
        options = _build_options(input_payload, resolved)
        options["ability_name"] = ability_name
        query = input_payload["query"]
        if (record is None) != (probe_connection_id is not None):
            raise ValueError("Search requires a runtime recorder or a connection probe")
        if (
            not isinstance(budget_guard, ProviderBudgetService)
            or budget_session is None
            or budget_run is None
        ):
            raise WebSearchProviderError(
                "provider.budget_configuration_missing", "Search requires a CNY budget"
            )
        if site_id != budget_run.site_id or run_id not in (
            budget_run.run_id,
            f"{budget_run.run_id}:automatic-web-search",
        ):
            raise WebSearchProviderError("web_search.source_unavailable", "Mismatched search run")
        provider = options["provider"]
        source = options["source_type"]
        preview = source == "deepseek_fetch"
        if preview and (
            run_id != budget_run.run_id
            or budget_run.execution_kind != "web_search"
            or probe_connection_id is not None
        ):
            raise WebSearchContractViolation(
                "web_search.unsupported_source", "Preview requires a direct request"
            )
        origin = SEARCH_ORIGINS[provider]
        key, amount = self._connection(budget_session, provider, source, probe_connection_id)
        usage = WebSearchProviderUsage(
            provider, source, "cloud-managed", self.settings.deployment_region or "unspecified", 0,
        )
        with httpx.Client(base_url=origin, timeout=15, trust_env=False, follow_redirects=False,
                          headers={"Authorization": f"Bearer {key}"}) as client:
            count = options["max_results"]
            if preview:
                request = fetch_request(client, query)
            elif provider == "deepseek_search":
                request = search_request(client, query, count)
            else:
                hot = source == "zhihu_hot_list"
                request = client.build_request(
                    "GET", "/api/v1/content/hot_list" if hot else "/api/v1/content/zhihu_search",
                    params={"Limit": count} if hot else {"Query": query, "Count": count},
                    headers={"X-Request-Timestamp": str(int(time.time())), "App": "web"},
                )
            try:
                settle = budget_guard.claim_native_query(
                    session=budget_session, run=budget_run, provider_ids=tuple(SEARCH_ORIGINS),
                    attempt=NativeTextBudgetAttempt(provider, source, usage.instance_id, 0),
                    unit="page" if preview else "query",
                    endpoint=str(request.url.copy_with(query=None)), amount=amount,
                )
            except ProviderExecutionError as error:
                raise WebSearchProviderError(error.error_code, error.message) from error
            budget_session.commit()
            started = time.monotonic()
            result: dict[str, Any] = {}
            billable = None
            failure = "Cloud-managed search failed"
            try:
                response = client.send(request)
                if response.status_code != 200:
                    if provider == "deepseek_search":
                        billable = False
                    usage.error_code = _map_provider_http_error(response)
                elif response_too_large(
                    response,
                    max_bytes=MAX_READER_RESPONSE_BYTES if preview else MAX_PROVIDER_RESPONSE_BYTES,
                ):
                    usage.error_code = "provider.response_too_large"
                elif preview:
                    page, billable = parse_fetch(response)
                    result = _page_preview(query, page, options)
                else:
                    if provider == "deepseek_search":
                        rows, billable = parse_search(response)
                        results = _normalize_results(
                            rows, intent=options["intent"], provider_id=provider
                        )
                    else:
                        items = _zhihu_items(response.json(), source)
                        billable = True
                        results = _normalize_zhihu_results(items, intent=options["intent"])
                    result = _build_result_json(provider_id=provider, query=query, options=options,
                                                results=_filter_domains(results, options)[:count])
            except httpx.TimeoutException:
                usage.error_code = "provider.timeout"
            except httpx.HTTPError as error:
                usage.error_code = "provider.network_error"
                # Never persist exception text: it may contain the URL or credentials.
                phase = _NETWORK_PHASES.get(type(error), "transport")
                failure = f"{failure} ({phase})"
            except (ValueError, TypeError, OverflowError, RecursionError):
                usage.error_code = "provider.output_contract_invalid"
            usage.latency_ms = max(0, int((time.monotonic() - started) * 1000))
            with settle(billable) as proof:
                if record is not None:
                    record(usage, proof, result)
            if usage.error_code:
                raise WebSearchProviderError(
                    usage.error_code, failure, usage=usage
                )
            return WebSearchExecutionResult(result, usage)

    def _connection(
        self, session: Session, provider: str, source: str, probe_connection_id: str | None,
    ) -> tuple[str, float]:
        rows = list(session.scalars(
            select(ProviderConnection)
            .where(
                ProviderConnection.enabled.is_(True),
            )
            .execution_options(populate_existing=True)
        ))
        matches = execution_connections_by_provider(
            row for row in rows if row.provider_type == "web_search_provider"
        ).get(provider, [])
        if len(matches) == 1:
            row = matches[0]
            config = row.config_json if isinstance(row.config_json, dict) else {}
            price = search_price(config, provider, source, row.base_url)
            if (price is not None and config.get("kind") == "web_search_provider"
                    and config.get("provider_id") == provider
                    and (probe_connection_id is None or probe_connection_id == row.connection_id)):
                owner = (deepseek_account(rows, self.settings.environment)
                         if provider == "deepseek_search" else row)
                if owner is None:
                    raise WebSearchProviderError(
                        "web_search.source_unavailable", "DeepSeek account unavailable"
                    )
                try:
                    key = decrypt_provider_connection_secret(
                        owner.secret_ciphertext, settings=self.settings
                    )
                    if key and key.isascii() and key.isprintable() and key.strip() == key:
                        return key, price
                except RuntimeError:
                    pass
        raise WebSearchProviderError(
            "web_search.source_unavailable", "A priced search connection is required"
        )


def search_price(config: dict[str, Any], provider: str, source: str, base_url: str) -> float | None:
    if not base_url or base_url.rstrip("/") != SEARCH_ORIGINS.get(provider):
        return None
    if provider == "zhihu":
        rates = config.get("query_prices_cny")
        if (
            not isinstance(rates, dict)
            or rates.keys() - ZHIHU_SOURCES.values()
            or "query_price_cny" in config
        ):
            return None
        config = {**config, "query_price_cny": rates.get(source)}
    elif (
        provider == "deepseek_search"
        and source == "deepseek_fetch"
        and "query_prices_cny" not in config
    ):
        return source_query_price(config, provider, base_url, unit="page")
    elif source != provider or "query_prices_cny" in config:
        return None
    return source_query_price(config, provider, base_url)


def _page_preview(url: str, page: dict[str, str], options: dict[str, Any]) -> dict[str, Any]:
    # Fetch does not attest the final URL. A paid page is not verified evidence.
    content = page["content"].strip()
    return {
        "artifact_type": "source_extraction_preview",
        "contract_version": SOURCE_EXTRACTION_PREVIEW_CONTRACT,
        "output_contract": SOURCE_EXTRACTION_PREVIEW_CONTRACT,
        "composition_role": "external_source_extraction_preview",
        "status": "blocked",
        "provider": options["provider"],
        "provider_mode": "cloud_managed_reader",
        "requested_provider": options["requested_provider"],
        "intent": options["intent"],
        "source_type": options["source_type"],
        "requested_url": url,
        "resolved_url": "",
        "url_match": page["url_match"],
        "title": page["title"][:MAX_RESULT_TITLE_CHARS],
        "language": "",
        "published_at": "",
        "content_hash": hashlib.sha256(content.encode()).hexdigest() if content else "",
        "char_count": len(content),
        "word_count": len(content.split()),
        "preview_start": content[:600],
        "preview_end": content[-600:],
        "coverage": {
            "level": "unavailable",
            "reader_bounded": True,
            "complete_capture_claimed": False,
            "warnings": ["Final URL unverified. Preview only."],
        },
        "content_trust": "untrusted_external_source",
        "prompt_injection_review_required": True,
        "result_count": 0,
        "results": [],
        "sources": [],
        "workflow_metadata": _web_search_workflow_metadata(options),
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }


def _build_options(payload: dict[str, Any], resolved: tuple[str, str, str, str]) -> dict[str, Any]:
    intent, requested, provider, source = resolved
    return {
        "intent": intent,
        "requested_provider": requested,
        "provider": provider,
        "source_type": source,
        "max_results": coerce_positive_int(payload.get("max_results"), default=5, maximum=10),
        "allowed_domains": _normalize_domain_list(payload.get("allowed_domains")),
        "blocked_domains": _normalize_domain_list(payload.get("blocked_domains")),
        "evidence_policy": payload.get("evidence_policy"),
    }


def _filter_domains(results: list[dict[str, Any]], options: dict[str, Any]) -> list[dict[str, Any]]:
    allowed, blocked = options["allowed_domains"], options["blocked_domains"]
    filtered = []
    for result in results:
        host = (urlsplit(result["url"]).hostname or "").rstrip(".")
        if any(host == d or host.endswith("." + d) for d in blocked):
            continue
        if not allowed or any(host == d or host.endswith("." + d) for d in allowed):
            filtered.append(result)
    return filtered


def _zhihu_items(payload: Any, source: str) -> list[dict[str, Any]]:
    if (
        not isinstance(payload, dict)
        or type(payload.get("Code")) is not int
        or payload["Code"] != 0
    ):
        raise ValueError("Invalid Zhihu response")
    data = payload.get("Data")
    items = data.get("Items") if isinstance(data, dict) else data
    if not isinstance(items, list) or not all(isinstance(item, dict) and item for item in items):
        raise ValueError("Invalid Zhihu items")
    if source == "zhihu_hot_list":
        return [
            {
                **item,
                "ContentType": item.get("ContentType") or "HotList",
                "ContentText": item.get("Summary") or "",
                "RankingScore": max(0.0, 1.0 - index * 0.02),
                "source": "zhihu_hot_list",
            }
            for index, item in enumerate(items)
        ]
    return items


def _build_result_json(
    *,
    provider_id: str,
    query: str,
    options: dict[str, Any],
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    evidence_policy = _resolve_evidence_policy(options.get("evidence_policy"))
    results = _apply_evidence_policy(results, evidence_policy)
    evidence_gate = _evidence_gate(results, evidence_policy)
    source_priority = _source_priority(str(options.get("intent") or "general_research"))
    evidence_pack = _build_search_evidence_pack(
        provider_id=provider_id,
        query=query,
        options=options,
        results=results,
        evidence_policy=evidence_policy,
        evidence_gate=evidence_gate,
    )
    atomic_outputs = _build_atomic_outputs(
        provider_id=provider_id,
        query=query,
        options=options,
        results=results,
        evidence_gate=evidence_gate,
    )
    return {
        "artifact_type": "web_search_results",
        "composition_role": "external_web_evidence",
        "status": "ready",
        "provider": provider_id,
        "provider_mode": str(
            options.get("provider_mode") or options.get("provider") or "cloud_managed"
        ),
        "requested_provider": str(options.get("requested_provider") or ""),
        "intent": str(options.get("intent") or "general_research"),
        "source_type": options["source_type"],
        "query_hash": _hash_query(query),
        "query_chars": len(query),
        "result_count": len(results),
        "source_priority": source_priority,
        "output_contract": SEARCH_EVIDENCE_PACK_CONTRACT,
        "evidence_gate": evidence_gate,
        "evidence_pack": evidence_pack,
        "atomic_outputs": atomic_outputs,
        "workflow_metadata": _web_search_workflow_metadata(options),
        "results": results,
        "sources": [
            {
                "title": str(item.get("title") or ""),
                "url": str(item.get("url") or ""),
                "source": provider_id,
            }
            for item in results
        ],
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }


def _web_search_workflow_metadata(options: dict[str, Any]) -> dict[str, Any]:
    metadata = dict(get_workflow_metadata(WEB_SEARCH_EVIDENCE_WORKFLOW_ID))
    metadata.update(
        {
            "workflow_kind": "fixed_evidence_workflow",
            "triggering_ability": str(options.get("ability_name") or WEB_SEARCH_ABILITY),
            "triggering_contract": WEB_SEARCH_CONTRACT,
            "intent": str(options.get("intent") or "general_research"),
            "cloud_output": "external_web_evidence",
            "output_contract": SEARCH_EVIDENCE_PACK_CONTRACT,
            "write_posture": "suggestion_only",
            "steps": metadata_projection_tokens(metadata.get("steps")),
            "stop_conditions": metadata_projection_tokens(metadata.get("stop_conditions")),
        }
    )
    return metadata


def _normalize_results(
    raw_results: list[Any],
    *,
    intent: str,
    provider_id: str,
    title_keys: tuple[str, ...] = ("title",),
    url_keys: tuple[str, ...] = ("url",),
    snippet_keys: tuple[str, ...] = ("content", "snippet"),
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw in raw_results:
        if not isinstance(raw, dict):
            continue
        title = _normalize_text(_first_value(raw, title_keys), limit=MAX_RESULT_TITLE_CHARS)
        url = provider_result_url(_first_value(raw, url_keys))
        snippet = _normalize_text(
            _first_value(raw, snippet_keys),
            limit=MAX_RESULT_SNIPPET_CHARS,
        )
        if not url and not title and not snippet:
            continue
        normalized.append(
            {
                "title": title or "Untitled result",
                "url": url,
                "snippet": snippet,
                "score": _coerce_score(raw.get("score")),
                "source": provider_id,
                "suggested_use": _suggested_use(intent),
                "write_posture": "suggestion_only",
                "direct_wordpress_write": False,
            }
        )
    return normalized


def _normalize_zhihu_results(
    raw_results: list[dict[str, Any]],
    *,
    intent: str,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_results:
        title = _normalize_text(raw.get("Title") or raw.get("title"), limit=MAX_RESULT_TITLE_CHARS)
        url = provider_result_url(raw.get("Url") or raw.get("url"))
        snippet = _normalize_text(
            raw.get("ContentText") or raw.get("Summary") or raw.get("summary"),
            limit=MAX_RESULT_SNIPPET_CHARS,
        )
        if not url and not title and not snippet:
            continue
        dedupe_key = url or f"title:{title}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        raw_source = str(raw.get("source") or "")
        if raw_source == "zhihu_hot_list":
            source = raw_source
        else:
            source = "zhihu"
        normalized.append(
            {
                "title": title or "Untitled Zhihu result",
                "url": url,
                "snippet": snippet,
                "score": _coerce_score(raw.get("RankingScore")),
                "source": source,
                "content_type": _normalize_token(
                    raw.get("ContentType") or raw.get("content_type") or "",
                    limit=48,
                ),
                "content_id": _normalize_token(raw.get("ContentID") or "", limit=96),
                "author_name": _normalize_text(raw.get("AuthorName") or "", limit=120),
                "comment_count": max(0, _coerce_int(raw.get("CommentCount"))),
                "vote_up_count": max(0, _coerce_int(raw.get("VoteUpCount"))),
                "authority_level": _normalize_token(raw.get("AuthorityLevel") or "", limit=16),
                "edit_time": max(0, _coerce_int(raw.get("EditTime"))),
                "thumbnail_url": provider_result_url(raw.get("ThumbnailUrl") or ""),
                "suggested_use": _suggested_use(intent),
                "write_posture": "suggestion_only",
                "direct_wordpress_write": False,
            }
        )
    return normalized


def _resolve_evidence_policy(value: Any) -> dict[str, Any]:
    raw = value if isinstance(value, dict) else {}
    min_score = _coerce_float(raw.get("min_score"), default=0.0)
    required_sources = coerce_positive_int(raw.get("required_sources"), default=1, maximum=5)
    no_hit_policy = str(raw.get("no_hit_policy") or "abstain").strip()
    if no_hit_policy not in {"abstain", "fallback_to_general"}:
        no_hit_policy = "abstain"
    return {
        "min_score": max(0.0, min(1.0, min_score)),
        "required_sources": required_sources,
        "no_hit_policy": no_hit_policy,
    }


def _apply_evidence_policy(
    results: list[dict[str, Any]],
    evidence_policy: dict[str, Any],
) -> list[dict[str, Any]]:
    min_score = float(evidence_policy.get("min_score") or 0.0)
    return [item for item in results if float(item.get("score") or 0.0) >= min_score]


def _evidence_gate(
    results: list[dict[str, Any]],
    evidence_policy: dict[str, Any],
) -> dict[str, Any]:
    source_count = len([item for item in results if str(item.get("url") or "")])
    required_sources = int(evidence_policy.get("required_sources") or 1)
    passed = source_count >= required_sources
    return {
        "status": "passed" if passed else "insufficient_evidence",
        "min_score": float(evidence_policy.get("min_score") or 0.0),
        "required_sources": required_sources,
        "source_count": source_count,
        "no_hit_policy": str(evidence_policy.get("no_hit_policy") or "abstain"),
        "allows_web_grounded_assertion": passed,
        "guidance": (
            "Use returned web sources as external grounding evidence."
            if passed
            else "Do not state time-sensitive or external facts as verified from web search."
        ),
    }


def _suggested_use(intent: str) -> str:
    return {
        "article_background": "article_background_source",
        "fact_check": "verify_external_fact",
        "news": "time_sensitive_context",
        "writing_context": "external_writing_context",
        "competitor_research": "competitor_context",
        "pricing_snapshot": "pricing_context",
        "product_comparison": "product_comparison_context",
        "source_discovery": "source_candidate",
        "external_links": "external_link_candidate",
        "zhihu_research": "zhihu_audience_question_or_topic_signal",
        "zhihu_hot_topics": "zhihu_hot_topic_candidate",
    }.get(intent, "external_research")


def _build_search_evidence_pack(
    *,
    provider_id: str,
    query: str,
    options: dict[str, Any],
    results: list[dict[str, Any]],
    evidence_policy: dict[str, Any],
    evidence_gate: dict[str, Any],
) -> dict[str, Any]:
    intent = str(options.get("intent") or "general_research")
    source_cards = [_source_card(item, provider_id=provider_id) for item in results]
    source_count = len([item for item in source_cards if str(item.get("url") or "")])
    source_priority = _source_priority(intent)
    return {
        "artifact_type": "search_evidence_pack",
        "contract_version": SEARCH_EVIDENCE_PACK_CONTRACT,
        "pack_type": _evidence_pack_type(intent),
        "intent": intent,
        "status": str(evidence_gate.get("status") or "insufficient_evidence"),
        "query_hash": _hash_query(query),
        "result_count": len(results),
        "source_count": source_count,
        "required_sources": int(evidence_policy.get("required_sources") or 1),
        "provider": provider_id,
        "source_priority": source_priority,
        "source_requirements": _source_requirements(intent),
        "sections": _evidence_pack_sections(intent),
        "source_cards": source_cards,
        "citation_candidates": source_cards,
        "guidance": _evidence_pack_guidance(intent, evidence_gate),
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }


def _build_atomic_outputs(
    *,
    provider_id: str,
    query: str,
    options: dict[str, Any],
    results: list[dict[str, Any]],
    evidence_gate: dict[str, Any],
) -> dict[str, Any]:
    intent = str(options.get("intent") or "general_research")
    source_cards = [_source_card(item, provider_id=provider_id) for item in results]
    topic_candidates = _topic_candidates_from_results(
        results,
        provider_id=provider_id,
        intent=intent,
    )
    source_refs = [
        {
            "title": str(card.get("title") or ""),
            "url": str(card.get("url") or ""),
            "source": str(card.get("source") or provider_id),
        }
        for card in source_cards
        if str(card.get("url") or "")
    ]
    return {
        "artifact_type": "atomic_knowledge_outputs",
        "contract_versions": sorted(ATOMIC_OUTPUT_CONTRACTS),
        "source_evidence": {
            "artifact_type": "source_evidence_set",
            "contract_version": SOURCE_EVIDENCE_CONTRACT,
            "status": str(evidence_gate.get("status") or "insufficient_evidence"),
            "query_hash": _hash_query(query),
            "provider": provider_id,
            "intent": intent,
            "result_count": len(source_cards),
            "items": source_cards,
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        },
        "topic_candidates": {
            "artifact_type": "topic_candidate_set",
            "contract_version": TOPIC_CANDIDATE_CONTRACT,
            "status": "ready" if topic_candidates else "empty",
            "query_hash": _hash_query(query),
            "provider": provider_id,
            "intent": intent,
            "result_count": len(topic_candidates),
            "items": topic_candidates,
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        },
        "grounded_answer": {
            "artifact_type": "grounded_answer_preview",
            "contract_version": GROUNDED_ANSWER_CONTRACT,
            "status": "not_generated",
            "query_hash": _hash_query(query),
            "answer_text": "",
            "source_refs": source_refs,
            "generation_policy": (
                "A downstream answer composer may use source_evidence only when "
                "evidence_gate.status=passed; this Web Search runtime does not "
                "generate final answer text."
            ),
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        },
    }


def _topic_candidates_from_results(
    results: list[dict[str, Any]],
    *,
    provider_id: str,
    intent: str,
) -> list[dict[str, Any]]:
    if intent not in {"zhihu_hot_topics", "zhihu_research"}:
        return []
    candidates: list[dict[str, Any]] = []
    for index, item in enumerate(results):
        title = _normalize_text(item.get("title"), limit=MAX_RESULT_TITLE_CHARS)
        if not title:
            continue
        url = provider_result_url(item.get("url"))
        source = str(item.get("source") or provider_id)
        candidates.append(
            {
                "title": title,
                "url": url,
                "signal": _normalize_text(
                    item.get("snippet"),
                    limit=MAX_RESULT_SNIPPET_CHARS,
                ),
                "source": source,
                "rank": index + 1,
                "score": float(item.get("score") or 0.0),
                "suggested_use": str(item.get("suggested_use") or _suggested_use(intent)),
                "evidence_refs": [url] if url else [],
                "next_action": (
                    "manual_topic_selection_then_focused_research"
                    if intent == "zhihu_hot_topics"
                    else "manual_angle_selection_and_source_review"
                ),
                "write_posture": "suggestion_only",
                "direct_wordpress_write": False,
            }
        )
    return candidates


def _source_card(item: dict[str, Any], *, provider_id: str) -> dict[str, Any]:
    card = {
        "title": _normalize_text(item.get("title"), limit=MAX_RESULT_TITLE_CHARS),
        "url": provider_result_url(item.get("url")),
        "snippet": _normalize_text(item.get("snippet"), limit=MAX_RESULT_SNIPPET_CHARS),
        "source": str(item.get("source") or provider_id),
        "suggested_use": str(item.get("suggested_use") or ""),
        "citation_candidate": bool(item.get("url")),
        "write_posture": "suggestion_only",
        "direct_wordpress_write": False,
    }
    for key in (
        "content_type",
        "content_id",
        "author_name",
        "comment_count",
        "vote_up_count",
        "authority_level",
        "edit_time",
        "thumbnail_url",
    ):
        if key in item and item[key] not in {"", None}:
            card[key] = item[key]
    return card


def _evidence_pack_type(intent: str) -> str:
    return {
        "article_background": "article_background",
        "fact_check": "fact_check",
        "competitor_research": "competitor_snapshot",
        "pricing_snapshot": "pricing_snapshot",
        "product_comparison": "product_comparison",
        "zhihu_research": "zhihu_writing_research",
        "zhihu_hot_topics": "zhihu_hot_topic_pool",
    }.get(intent, "external_research")


def _evidence_pack_sections(intent: str) -> list[str]:
    return {
        "article_background": [
            "current_background",
            "citation_candidates",
            "risk_notes",
        ],
        "fact_check": [
            "claims_to_verify",
            "supporting_sources",
            "manual_review_notes",
        ],
        "competitor_research": [
            "competitor_sources",
            "positioning_signals",
            "comparison_notes",
        ],
        "pricing_snapshot": [
            "pricing_sources",
            "plan_or_offer_signals",
            "freshness_notes",
        ],
        "product_comparison": [
            "product_sources",
            "feature_signals",
            "comparison_notes",
        ],
        "zhihu_research": [
            "zhihu_topic_candidates",
            "audience_questions",
            "citation_candidates",
            "risk_notes",
        ],
        "zhihu_hot_topics": [
            "hot_topic_candidates",
            "topic_selection_signals",
            "manual_review_notes",
        ],
    }.get(intent, ["external_sources", "citation_candidates", "risk_notes"])


def _evidence_pack_guidance(intent: str, evidence_gate: dict[str, Any]) -> str:
    if str(evidence_gate.get("status") or "") != "passed":
        return (
            "Treat this pack as insufficient evidence and ask for manual review before "
            "making current factual claims."
        )
    return {
        "article_background": (
            "Use as a pre-writing background pack. Cite sources for current claims "
            "and keep final writes local-governed."
        ),
        "fact_check": (
            "Use as supporting evidence for claim review. Prefer official or primary "
            "sources and do not mark unsupported claims as verified."
        ),
        "competitor_research": (
            "Use as a lightweight competitor snapshot, not a durable competitor database."
        ),
        "pricing_snapshot": (
            "Use as a point-in-time pricing snapshot. Prefer official pricing or "
            "documentation pages and re-check before publishing pricing claims."
        ),
        "product_comparison": (
            "Use as a lightweight comparison input. Confirm important claims manually "
            "before publishing."
        ),
        "zhihu_research": (
            "Use Zhihu results as pre-writing research, audience-question signals, "
            "and citation candidates. Do not copy or rewrite source content as final article text."
        ),
        "zhihu_hot_topics": (
            "Use Zhihu hot-list items as topic-selection signals only. Choose topics manually, "
            "then run focused research before drafting."
        ),
    }.get(
        intent,
        (
            "Use returned web sources as external grounding evidence. Keep conclusions "
            "suggestion-only."
        ),
    )


def _source_priority(intent: str) -> str:
    return {
        "fact_check": "official_or_primary_sources",
        "pricing_snapshot": "official_pricing_or_docs",
    }.get(intent, "external_sources")


def _source_requirements(intent: str) -> list[str]:
    return {
        "fact_check": [
            "Prefer official, primary, standards, documentation, or source-of-record pages.",
            "Use secondary sources only as context unless they directly cite a primary source.",
        ],
        "pricing_snapshot": [
            "Prefer official pricing, billing, plan, documentation, or changelog pages.",
            (
                "Treat third-party pricing pages as fallback context and re-check "
                "official pages before publishing."
            ),
        ],
        "zhihu_research": [
            "Use Zhihu links as source candidates and audience-demand signals.",
            "Do not copy source wording into the final article without review and attribution.",
        ],
        "zhihu_hot_topics": [
            "Use hot-list items as trend and topic-selection signals.",
            "Run focused research and source verification before drafting or publishing.",
        ],
    }.get(intent, [])


def _normalize_domain_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_DOMAIN_FILTERS:
        raise WebSearchContractViolation("web_search.invalid_domains", "Invalid search domains")
    domains: list[str] = []
    seen: set[str] = set()
    for item in value:
        domain = str(item or "").strip().lower()
        if "://" in domain:
            try:
                domain = urlsplit(domain).hostname or ""
            except ValueError:
                raise WebSearchContractViolation(
                    "web_search.invalid_domains", "Invalid search domain"
                ) from None
        domain = domain.strip("/")
        if not domain or "/" in domain:
            raise WebSearchContractViolation("web_search.invalid_domains", "Invalid search domain")
        if domain in seen:
            continue
        seen.add(domain)
        domains.append(domain)
    return domains


def _normalize_text(value: Any, *, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip()


def _normalize_token(value: Any, *, limit: int) -> str:
    return _normalize_text(value, limit=limit).replace(" ", "")


def _first_value(raw: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = raw.get(key)
        if value:
            return value
    return ""



def _coerce_score(value: Any) -> float:
    return max(0.0, min(1.0, _coerce_float(value, default=1.0)))


def _coerce_float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _hash_query(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def _map_provider_http_error(
    response: httpx.Response, *, default: str = "provider.upstream_error",
) -> str:
    if response.status_code in {401, 403}:
        return "provider.auth_invalid"
    if response.status_code == 429:
        return "provider.rate_limited"
    if response.status_code >= 500:
        return "provider.unavailable"
    return default
