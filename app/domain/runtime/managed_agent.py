"""Signed, pull-driven managed tasks backed by the Cloud runtime repository."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.adapters.providers.zhipu_managed import READER_CALL_LIMIT, ManagedAgentClient, ZhipuReplay
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import RunRecord, SiteKnowledgeSearchMetric
from app.core.secrets import decrypt_runtime_execution_input, encrypt_runtime_execution_input
from app.core.security import RequestAuthContext
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.managed_search_evidence import binding_digest
from app.domain.runtime.managed_settlement import authorize_delivery_fee, record_delivery, reserve
from app.domain.runtime.models import RuntimeRequest
from app.domain.runtime.service import RuntimeService
from app.domain.runtime.zhipu_replay_grant import ReplayGrant
from app.domain.site_knowledge.contracts import (
    NATIVE_ARTICLES_SURFACE,
    SITE_KNOWLEDGE_ABILITY_FAMILY,
    SITE_KNOWLEDGE_CONTRACTS,
    SITE_KNOWLEDGE_DATA_CLASSIFICATION,
    SITE_KNOWLEDGE_EXECUTION_KIND,
    SITE_KNOWLEDGE_PROFILE_ID,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
)
from app.domain.site_knowledge.metrics import _query_hash

ABILITY = "npcink-cloud/managed-agent-pilot"
ArticleID = Annotated[int, Field(gt=0, le=2**53 - 1)]
EventID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Match(Strict):
    id: ArticleID
    title: str = Field(min_length=1, max_length=300)


class SearchResult(Strict):
    matches: list[Match] = Field(max_length=5)
    degraded: bool


class Article(Strict):
    id: ArticleID
    text: str = Field(max_length=2000)
    truncated: bool

    def scope_label(self) -> str:
        if not self.text.strip():
            return f"#{self.id} 无正文"
        return f"#{self.id} 正文节选" if self.truncated else f"#{self.id} 正文"


class Page(Article):
    # Offset refers to exact UTF-8 bytes, including leading and trailing whitespace.
    model_config = ConfigDict(str_strip_whitespace=False)
    offset: int = Field(ge=0, le=16000)
    next_offset: int = Field(ge=0, le=24000)
    links: int = Field(ge=0, le=1000000)
    images: int = Field(ge=0, le=1000000)


class ReadResult(Strict):
    articles: list[Page | Article] = Field(max_length=3)


class PostChecks(Match):
    manual_excerpt: bool | Literal["unknown"]
    featured_media: bool | Literal["unknown"]
    categories: bool | Literal["unknown"]


class RecentResult(Strict):
    posts: list[PostChecks] = Field(max_length=5)


class Recent(Strict):
    limit: int = Field(ge=1, le=5)


class Window(Recent):
    order: Literal["ASC", "DESC"]
    membership: bool
    date_after: str | None = None
    date_before: str | None = None

    @model_validator(mode="after")
    def bounds(self) -> Window:
        for key in ("date_after", "date_before"):
            if key in self.model_fields_set:
                day = getattr(self, key)
                if not day or datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day:
                    raise ValueError("Invalid calendar day")
        if self.date_after and self.date_before and self.date_after > self.date_before:
            raise ValueError("Reversed dates")
        return self


Labels = Annotated[list[Annotated[str, Field(min_length=1, max_length=240)]], Field(max_length=30)]


class ListedPost(PostChecks):
    published: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$")
    category_names: Labels | None = None
    tags: Labels | None = None


class WindowResult(Strict):
    window: list[ListedPost] = Field(max_length=5)
    total: int = Field(ge=0, le=2**53 - 1)


class Directory(Strict):
    taxonomy: Literal["category", "post_tag"]


class Term(Strict):
    name: str = Field(min_length=1, max_length=200)
    count: int = Field(ge=0, le=2**53 - 1)


class DirectoryResult(Directory):
    total: int = Field(ge=0, le=2**53 - 1)
    terms: list[Term] = Field(max_length=10)


class Result(Strict):
    id: EventID
    data: SearchResult | ReadResult | RecentResult | DirectoryResult | WindowResult
    search_run_id: str | None = Field(default=None, max_length=191)


class Step(Strict):
    task_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    actor: str = Field(pattern=r"^[0-9a-f]{64}$")
    action: Literal["start", "poll", "submit", "delivered"]
    reader: Literal["markdown.v1", "markdown.v2", "markdown.v3", "markdown.v4"] | None = None
    answer_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    task: str | None = Field(default=None, min_length=1, max_length=1000)
    results: list[Result] | None = Field(default=None, min_length=1, max_length=3)

    @model_validator(mode="after")
    def exact_fields(self) -> Step:
        extra = {
            "start": {"task", "reader"} if self.reader else {"task"},
            "submit": {"results"},
            "poll": set(),
            "delivered": {"answer_sha256"},
        }[self.action]
        if self.model_fields_set != {"action", "task_id", "actor"} | extra or any(
            getattr(self, key) is None for key in extra
        ):
            raise ValueError("Invalid managed task step")
        return self


class Search(Strict):
    query: str = Field(min_length=1, max_length=80)


class Read(Strict):
    ids: list[ArticleID] = Field(min_length=1, max_length=3)


class ReadPage(Read):
    offset: int = Field(ge=0, le=16000)


class Call(Strict):
    id: EventID
    name: Literal[
        "search_articles", "get_article", "list_recent_posts", "list_taxonomy_terms", "list_posts"
    ]
    input: Search | ReadPage | Read | Recent | Directory | Window


PendingCalls = Annotated[list[Call], Field(min_length=1, max_length=READER_CALL_LIMIT)]
CALLS: TypeAdapter[list[Call]] = TypeAdapter(PendingCalls)


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _reject(status: int = 409) -> RuntimeErrorBase:
    return RuntimeErrorBase(status, "managed_agent.invalid_step", "Task step unavailable")


class _OutsideScope(ValueError):
    """One well-formed read can be declined without disclosing any article data."""


def _pending(
    state: dict[str, Any],
    raw: object,
    *,
    terms: bool = False,
    recent: bool = False,
    reader: bool = False,
) -> list[dict[str, Any]]:
    calls = CALLS.validate_python(raw, strict=True)
    seen = set(state["seen"])
    if len(calls) > 1 and (
        not terms or any(c.name not in ("list_posts", "list_taxonomy_terms") for c in calls)
    ):
        raise ValueError("Invalid batch scope")
    if terms and not state.get("listed_reader") and len(seen) + len(calls) > READER_CALL_LIMIT:
        raise ValueError("Reader call limit")
    directories = set(state.get("directories", {}))
    windows = [w["args"] for w in state.get("windows", [])]
    for call in calls:
        if call.id in seen:
            raise ValueError("Repeated event")
        seen.add(call.id)
        if "recent_count" in state:
            raise ValueError("Recent list already submitted")
        if call.name == "list_posts" and isinstance(call.input, Window):
            args = call.input.model_dump(exclude_none=True)
            if not terms or len(windows) >= 2 or args in windows:
                raise ValueError("Invalid list scope")
            windows.append(args)
        elif call.name == "list_taxonomy_terms" and isinstance(call.input, Directory):
            if not terms or call.input.taxonomy in directories:
                raise ValueError("Invalid directory scope")
            directories.add(call.input.taxonomy)
        elif call.name == "list_recent_posts" and type(call.input) is Recent:
            if terms or not recent or state["queries"] or state["seen"] or len(calls) != 1:
                raise ValueError("Invalid recent list scope")
        elif call.name == "search_articles" and isinstance(call.input, Search):
            if state["queries"]:
                raise ValueError("Search limit")
            state["queries"].append(call.input.query)
        elif call.name == "get_article" and isinstance(call.input, Read):
            ids = call.input.ids
            if len(set(ids)) != len(ids):
                raise ValueError("Repeated article")
            candidates = set(state["hits"])
            if state.get("listed_reader"):
                candidates.update(state.get("listed_ids", []))
            if not set(ids) <= candidates:
                if (
                    state.get("listed_reader")
                    and state["seen"]
                    and not state["read"]
                    and not state.get("declined")
                    and isinstance(call.input, ReadPage)
                    and not call.input.offset
                ):
                    raise _OutsideScope(call.id)
                raise ValueError("Read outside search results")
            if reader != isinstance(call.input, ReadPage) or len(calls) != 1:
                raise ValueError("Invalid reader profile")
            if isinstance(call.input, ReadPage) and call.input.offset:
                if (
                    len(ids) != 1
                    or state.get("next_offsets", {}).get(str(ids[0])) != call.input.offset
                    or state.get("continuations", 0) >= 2
                ):
                    raise ValueError("Invalid continuation")
                state["continuations"] = state.get("continuations", 0) + 1
            elif state["read"]:
                raise ValueError("Repeated read")
            if state.get("listed_reader") and not state["read"]:
                state["read_hit"] = bool(set(ids).intersection(state["hits"]))
            state["read"] = True
        else:
            raise ValueError("Invalid arguments")
    return [c.model_dump(exclude_none=True) for c in calls]


def _search_fingerprint(settings: Settings, site: str, query: str) -> str:
    # Pin the exact native public-post lookup before exposing its key. Neither
    # the submitter nor the retrieved child supplies the expected input/policy.
    version = SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_SEARCH_ABILITY]
    request = RuntimeRequest(
        site_id=site,
        ability_name=SITE_KNOWLEDGE_SEARCH_ABILITY,
        ability_family=SITE_KNOWLEDGE_ABILITY_FAMILY,
        channel="openapi",
        execution_kind=SITE_KNOWLEDGE_EXECUTION_KIND,
        profile_id=SITE_KNOWLEDGE_PROFILE_ID,
        contract_version=version,
        data_classification=SITE_KNOWLEDGE_DATA_CLASSIFICATION,
        storage_mode="result_only",
        retention_ttl=86400,
        timeout_seconds=20,
        retry_max=0,
        explicit_zero_retries=True,
        policy={"allow_fallback": False},
        input_payload={
            "contract_version": version,
            "search_surface": NATIVE_ARTICLES_SURFACE,
            "query": query,
            "intent": "site_search",
            "result_granularity": "document",
            "max_results": 5,
            "filters": {"post_types": ["post"], "source_types": ["post"], "status": ["publish"]},
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        },
    )
    service = RuntimeService(settings.database_url, settings=settings, providers={})
    return service.run_lifecycle_service.build_request_fingerprint(
        request, service._build_site_knowledge_policy(request)
    )


def _bind_search(
    repo: RuntimeRepository,
    parent: RunRecord,
    call: dict[str, Any],
    result: Result,
    expected: str | None,
) -> None:
    # The pending key was minted under the owner-checked parent lock, not by the
    # model or submitter. The echoed run ID is a consistency check, never authority.
    key = call.get("search_key")
    if (
        not key
        or not expected
        or not result.search_run_id
        or not isinstance(result.data, SearchResult)
    ):
        raise _reject()
    pair = repo.session.execute(
        select(RunRecord, SiteKnowledgeSearchMetric)
        .join(SiteKnowledgeSearchMetric, SiteKnowledgeSearchMetric.run_id == RunRecord.run_id)
        .where(
            RunRecord.site_id == parent.site_id,
            RunRecord.idempotency_key == key,
            RunRecord.request_fingerprint == expected,
            RunRecord.ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY,
            RunRecord.contract_version == SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_SEARCH_ABILITY],
            RunRecord.execution_kind == "knowledge",
            RunRecord.status == "succeeded",
            RunRecord.result_purged_at.is_(None),
            RunRecord.cancel_requested_at.is_(None),
            RunRecord.canceled_at.is_(None),
            RunRecord.error_code.is_(None),
            RunRecord.retention_expires_at > datetime.now(UTC),
            SiteKnowledgeSearchMetric.site_id == parent.site_id,
            SiteKnowledgeSearchMetric.status == "succeeded",
            SiteKnowledgeSearchMetric.intent == "site_search",
            SiteKnowledgeSearchMetric.max_results == 5,
            SiteKnowledgeSearchMetric.query_hash
            == _query_hash(" ".join(call["input"]["query"].split())),
        )
        .with_for_update()
    ).one_or_none()
    if pair is None:
        raise _reject()
    child, metric = pair
    evidence = child.result_json
    if child.run_id != result.search_run_id or not isinstance(evidence, dict):
        raise _reject()
    rank = evidence.get("rerank")
    rows = evidence.get("results")
    ids = [m.id for m in result.data.matches]
    # Cloud owns native hit IDs and ordering, not WordPress titles. Never restore
    # a visibility-filtered item: if the projection changed, stop this submit.
    if (
        evidence.get("search_surface") != NATIVE_ARTICLES_SURFACE
        or evidence.get("status") != "ready"
        or evidence.get("write_posture") != "suggestion_only"
        or evidence.get("direct_wordpress_write") is not False
        or evidence.get("intent") != "site_search"
        or evidence.get("result_granularity") != "document"
        or not isinstance(rank, dict)
        or rank.get("status") not in ("disabled", "skipped", "applied", "failed")
        or result.data.degraded != (rank["status"] == "failed")
        or metric.result_count != len(ids)
        or len(set(ids)) != len(ids)
        or rows != [{"source_type": "post", "source_id": i, "post_id": i} for i in ids]
    ):
        raise _reject()
    # One search per task. Commit the verified link with the existing send fence;
    # this describes tool evidence, not proof of downstream delivery.
    call_digest = _digest(call["id"])
    parent.policy_json = {
        **(parent.policy_json or {}),
        "managed_search": {
            "call_digest": call_digest,
            "run_id": child.run_id,
            "binding_digest": binding_digest(parent, call_digest, child),
        },
    }


def _validate_results(
    state: dict[str, Any],
    results: list[Result],
    *,
    parent: RunRecord,
    repo: RuntimeRepository,
) -> None:
    calls = state["calls"]
    if [r.id for r in results] != [c["id"] for c in calls]:
        raise _reject()
    for call, result in zip(calls, results, strict=True):
        if call["name"] == "search_articles":
            _bind_search(repo, parent, call, result, state.get("search_fingerprint"))
        elif "search_run_id" in result.model_fields_set:
            raise _reject()
        if call["name"] == "search_articles" and isinstance(result.data, SearchResult):
            state["hits"].extend(m.id for m in result.data.matches)
        elif call["name"] == "list_posts" and isinstance(result.data, WindowResult):
            args = call["input"]
            rows = result.data.window
            dates = [p.published for p in rows]
            if (
                len(rows) != min(args["limit"], result.data.total)
                or len({p.id for p in rows}) != len(rows)
                or dates != sorted(dates, reverse=args["order"] == "DESC")
            ):
                raise _reject()
            for row in rows:
                try:
                    day = datetime.strptime(row.published, "%Y-%m-%d %H:%M:%S").date().isoformat()
                except ValueError as exc:
                    raise _reject() from exc
                if (
                    not args.get("date_after", "0001-01-01")
                    <= day
                    <= args.get("date_before", "9999-12-31")
                ):
                    raise _reject()
                if args["membership"]:
                    if (
                        row.category_names is None
                        or row.tags is None
                        or (
                            isinstance(row.categories, bool)
                            and row.categories != bool(row.category_names)
                        )
                    ):
                        raise _reject()
                elif row.category_names is not None or row.tags is not None:
                    raise _reject()
            if state.get("listed_reader"):
                state.setdefault("listed_ids", []).extend(row.id for row in rows)
            state.setdefault("windows", []).append(
                dict(args=args, n=len(rows), total=result.data.total)
            )
        elif call["name"] == "list_taxonomy_terms" and isinstance(result.data, DirectoryResult):
            data = result.data
            counts = [term.count for term in data.terms]
            if (
                data.taxonomy != call["input"]["taxonomy"]
                or len(counts) != min(10, data.total)
                or counts != sorted(counts, reverse=True)
            ):
                raise _reject()
            state.setdefault("directories", {})[data.taxonomy] = data.total
        elif call["name"] == "list_recent_posts" and isinstance(result.data, RecentResult):
            posts = result.data.posts
            if len(posts) > call["input"]["limit"] or len({p.id for p in posts}) != len(posts):
                raise _reject()
            state["recent_count"] = len(posts)
        elif call["name"] == "get_article" and isinstance(result.data, ReadResult):
            ids = [a.id for a in result.data.articles]
            if len(ids) != len(set(ids)) or set(ids) != set(call["input"]["ids"]):
                raise _reject()
            for article in result.data.articles:
                if isinstance(article, Page) != ("offset" in call["input"]):
                    raise _reject()
                if isinstance(article, Page):
                    end = article.offset + len(article.text.encode())
                    if (
                        article.offset != call["input"]["offset"]
                        or not article.text.strip()
                        or article.truncated != bool(article.offset or article.next_offset)
                        or (
                            article.next_offset
                            and (article.next_offset != end or len(article.text) != 2000)
                        )
                    ):
                        raise _reject()
                    state.setdefault("next_offsets", {})[str(article.id)] = article.next_offset
                    state["article_scope"] = [
                        f"#{key} 正文" + ("节选" if val else "投影已读至末段")
                        for key, val in state["next_offsets"].items()
                    ]
        else:
            raise _reject()


def _catalog_only_history(state: dict[str, Any]) -> bool:
    expected = len(state.get("directories", {})) + len(state.get("windows", []))
    if state.get("listed_reader"):
        expected += int(bool(state.get("declined"))) + state.get("listed_reads", 0)
    return len(state["seen"]) == expected and (
        not state["queries"]
        or bool(state["calls"] and state["calls"][0]["name"] == "search_articles")
    )


def _scoped_answer(state: dict[str, Any], answer: str) -> str:
    # Only signed tool receipts, never IDs inferred from the model's prose.
    parts: list[str] = []
    if state.get("directories"):
        labels = {"category": "分类", "post_tag": "标签"}
        parts.extend(
            f"{labels[k]} {min(n, 10)}/{n} 项（按关联数降序）"
            for k, n in state["directories"].items()
        )
    for w in state.get("windows", []):
        args = w["args"]
        order = "最早" if args["order"] == "ASC" else "最新"
        dates = (
            f"{args.get('date_after', '不限')} 至 {args.get('date_before', '不限')}"
            if "date_after" in args or "date_before" in args
            else ""
        )
        parts.append(f"{dates}{order} {w['n']}/{w['total']} 篇")
    if state.get("declined"):
        parts.append("一次正文请求超出范围，未执行")
    if parts and not state["queries"] and not state.get("article_scope"):
        return f"本次范围：{'、'.join(parts)}，未读取正文。\n\n{answer}"
    if "recent_count" in state:
        return f"本次范围：最近 {state['recent_count']} 篇公开文章的字段，未读取正文。\n\n{answer}"
    if not state["queries"]:
        scope = "未检索本站文章"
    else:
        scope = f"检索返回 {len(state['hits'])} 个候选"
        if state.get("degraded"):
            scope += "（重排降级）"
    scope = "；".join([*parts, scope])
    evidence = state.get("article_scope", [])
    scope += "；" + ("、".join(evidence) if evidence else "未取得正文")
    return f"本次范围：{scope}。不代表全站。\n\n{answer}"


def _response(step: Step, state: dict[str, Any]) -> dict[str, Any]:
    visible = {k: state[k] for k in ("calls", "answer", "code", "receipt_required") if state.get(k)}
    if len(state.get("calls", [])) > 1:
        # WordPress reserves one read per signed poll. Never expose a second
        # item on submit (including replay of a previously accepted receipt).
        if step.action == "submit":
            return {"task_id": step.task_id, "status": "running"}
        visible["calls"] = [state["calls"][len(state.get("staged", []))]]
    return {"task_id": step.task_id, "status": state["status"], **visible}


def _save(run: RunRecord, settings: Settings, state: dict[str, Any]) -> None:
    run.execution_input_ciphertext = encrypt_runtime_execution_input(state, settings=settings)


def managed_run_id(site_id: str, task_id: str) -> str:
    return "run_" + _digest([ABILITY, site_id, task_id])


def advance(
    settings: Settings,
    client: ManagedAgentClient,
    auth: RequestAuthContext,
    step: Step,
    grant: ReplayGrant | None = None,
    *,
    delivery_credits: int | None = None,
) -> dict:
    # Bind the task to the original site, signing key and WP user. Keep private
    # state out of generic run projections, which are site- rather than user-scoped.
    owner = _digest([auth.site_id, auth.key_id, step.actor])
    rid = managed_run_id(auth.site_id, step.task_id)
    reserve_dispatch = getattr(client, "reserve", None)
    check_dispatch = getattr(client, "check_dispatch", None)
    formal = callable(reserve_dispatch)
    if formal and (not callable(check_dispatch) or delivery_credits is None or grant is not None):
        raise _reject()
    scoped = grant is not None or formal
    reader = type(client) is ZhipuReplay and grant is None and client.reader
    if step.reader in ("markdown.v2", "markdown.v3", "markdown.v4") and not formal:
        raise _reject()
    if step.reader and not (reader or (formal and settings.managed_binding is not None)):
        raise _reject()
    terms = type(client) is ZhipuReplay and grant is None and client.terms
    listed = False
    recent = type(client) is ZhipuReplay and grant is None and client.recent_posts
    now = datetime.now(UTC)
    with get_session(settings.database_url) as db:
        begin_sqlite_write(db)
        repo = RuntimeRepository(db)

        def binding() -> str:
            scope = client.session_scope
            if terms:
                scope = (*scope, "catalog.v4" if listed else "catalog.v3")
            if grant is not None:
                scope = grant.check(db, settings, auth.site_id, scope)
            return _digest(scope)

        def expiry_scope() -> str:
            # Exclude only the one-use instance ID, never for execution or tool access.
            assert grant is not None
            return _digest({**asdict(grant), "tested_scope": grant.tested_scope[:-1]})

        run = repo.get_run_for_update(rid)
        if run is None:
            if step.action != "start":
                raise _reject(404)
            if formal and step.reader:
                reader = True
                client.reader = True
                listed = step.reader == "markdown.v4"
                client.listed_reader = listed
                terms = listed or step.reader == "markdown.v3"
                client.terms = terms
                recent = step.reader == "markdown.v2"
                client.recent_posts = recent
            admission = (
                authorize_delivery_fee(settings, db, auth, delivery_credits)
                if formal and delivery_credits is not None
                else {}
            )
            state: dict[str, Any] = dict(
                owner=owner,
                reader=reader,
                recent=recent,
                terms=terms,
                listed_reader=listed,
                binding=binding(),
                status="running",
                seen=[],
                hits=[],
                queries=[],
                calls=[],
                read=False,
                receipts=[],
            )
            try:
                run = repo.create_run(
                    run_id=rid,
                    site_id=auth.site_id,
                    account_id=admission.get("account_id"),
                    subscription_id=admission.get("subscription_id"),
                    plan_version_id=admission.get("plan_version_id"),
                    ability_name=ABILITY,
                    ability_family="text",
                    skill_id="",
                    workflow_id="",
                    contract_version="pilot.v1",
                    channel="wordpress",
                    execution_kind="managed_agent",
                    execution_tier="cloud",
                    execution_pattern="inline",
                    data_classification="internal",
                    profile_id="managed-agent-pilot",
                    canonical_run_id=None,
                    status="running",
                    idempotency_key="managed:" + step.task_id,
                    request_fingerprint=_digest(step.task),
                    trace_id=auth.trace_id,
                    input_json={},
                    execution_input_ciphertext=None,
                    policy_json={"retention_ttl": 900, "storage_mode": "result_only"},
                )
            except IntegrityError:
                raise _reject() from None
            run.retention_expires_at = now + timedelta(minutes=15)
            if grant:
                state["deadline"] = now.timestamp() + 120
                state["expiry_scope"] = expiry_scope()
            if grant and grant.rehearsal_credits is not None:
                reserve(
                    settings,
                    db,
                    run,
                    client.model_id,
                    state["binding"],
                    grant.task_cny,
                    grant.rehearsal_credits,
                )
                if grant.signed_delivery:
                    run.policy_json = {**(run.policy_json or {}), "signed_delivery": True}
            elif callable(reserve_dispatch):
                # The formal adapter is host-only: reserve before the first provider POST.
                reserve_dispatch(db, run)
                run.policy_json = {
                    **(run.policy_json or {}),
                    "delivery_credits": delivery_credits,
                    "signed_delivery": True,
                }
                state["deadline"] = now.timestamp() + 120
        else:
            if run.site_id != auth.site_id or run.ability_name != ABILITY:
                raise _reject(404)
            if (
                run.result_purged_at
                or not run.retention_expires_at
                or run.retention_expires_at.replace(tzinfo=UTC) <= now
            ):
                raise _reject(410)
            state = decrypt_runtime_execution_input(
                run.execution_input_ciphertext, settings=settings
            )
            if state.get("owner") != owner or run.cancel_requested_at or run.canceled_at:
                raise _reject(404)
            resume = getattr(client, "resume", None)
            if formal and callable(resume):
                reader = state.get("reader") is True
                client.reader = reader
                listed = state.get("listed_reader") is True
                client.listed_reader = listed
                terms = state.get("terms") is True
                client.terms = terms
                recent = state.get("recent") is True
                client.recent_posts = recent
                resume(run, state)
            if step.action == "delivered":
                if state.get("delivered") and state["delivered"] == step.answer_sha256:
                    return {"task_id": step.task_id, "status": "succeeded"}
                if (
                    not state.get("receipt_required")
                    or not (run.policy_json or {}).get("signed_delivery")
                    or not (formal or (grant and grant.signed_delivery))
                    or state.get("binding") != binding()
                ):
                    raise _reject()
                if formal and callable(check_dispatch):
                    if (run.policy_json or {}).get("delivery_credits") != delivery_credits:
                        raise _reject()
                    check_dispatch(db, run, delivery=True)
                if not record_delivery(
                    settings,
                    db,
                    run,
                    step.answer_sha256 or "",
                    auth=auth if formal else None,
                ):
                    raise _reject()
                state.pop("receipt_required")
                state.pop("binding")
                state["delivered"] = step.answer_sha256
                _save(run, settings, state)
                db.commit()
                return {"task_id": step.task_id, "status": "succeeded"}
            if step.action == "start" and (
                run.request_fingerprint != _digest(step.task)
                or (formal and bool(step.reader) != reader)
                or (formal and (step.reader == "markdown.v2") != recent)
                or (formal and (step.reader == "markdown.v4") != listed)
                or (formal and (step.reader == "markdown.v3") != (terms and not listed))
            ):
                raise _reject()
            # Never disclose pending calls or send data to a replacement provider.
            # Terminal receipts require ownership, not an active provider session.
            replaced = run.status == "running" and state.get("binding") != binding()
            deadline = state.get("deadline")
            expired = isinstance(deadline, (int, float)) and now.timestamp() >= deadline
            if replaced and not (
                step.action == "poll"
                and expired
                and grant
                and state.get("expiry_scope") == expiry_scope()
            ):
                raise _reject()
            sent_at = state.get("sending")
            if isinstance(sent_at, (int, float)):
                if now.timestamp() - sent_at < 60:
                    return {"task_id": step.task_id, "status": "running"}
                state = dict(owner=owner, status="failed", code="dispatch_unknown")
                repo.mark_run_failed(run, error_code="dispatch_unknown", error_message="No receipt")
                _save(run, settings, state)
                db.commit()
                return _response(step, state)
            sid = state.get("session")
            if run.status == "running" and scoped and expired:
                code = (
                    "interrupt_unconfirmed"
                    if replaced or not isinstance(sid, str)
                    else client.stop_once(sid)
                )
                state = dict(owner=owner, status="failed", code=code)
                repo.mark_run_failed(run, error_code=code, error_message="Task deadline exceeded")
                _save(run, settings, state)
                db.commit()
                return _response(step, state)
            if run.status == "running" and state["calls"] and formal and callable(check_dispatch):
                # A cached tool request would otherwise bypass the transport hook.
                check_dispatch(db, run)
            # Never continue a legacy in-flight search from unbound hits.
            if (
                run.status == "running"
                and state.get("seen")
                and not (terms and _catalog_only_history(state))
                and not (recent and "recent_count" in state and not state["queries"])
                and not (run.policy_json or {}).get("managed_search")
            ):
                raise _reject()
            if step.action == "start" or run.status != "running":
                return _response(step, state)
            if step.action == "poll" and state["calls"]:
                return _response(step, state)

        accepted = step.results or []
        results = [r.model_dump(exclude_none=True) for r in accepted]
        receipt = _digest(results)
        if step.action == "submit":
            if receipt in state["receipts"]:
                return _response(step, state)
            if len(state["calls"]) > 1:
                staged = state.setdefault("staged", [])
                current = state["calls"][len(staged)]
                # Catalog checks only mutate directory/window summaries. Build
                # those once for the complete batch, not for unposted receipts.
                _validate_results({"calls": [current]}, accepted, parent=run, repo=repo)
                if len(staged) + 1 < len(state["calls"]):
                    staged.extend(results)
                    state["receipts"].append(receipt)
                    _save(run, settings, state)
                    db.commit()
                    return _response(step, state)
                results = state.pop("staged") + results
                accepted = [Result.model_validate(item) for item in results]
            _validate_results(state, accepted, parent=run, repo=repo)

        def fence() -> None:
            # Persist the send fence before either non-idempotent provider POST.
            # A crash cannot turn an unknown receipt into a second dispatch.
            state["sending"] = now.timestamp()
            _save(run, settings, state)
            db.commit()

        sending = step.action != "poll"
        if sending:
            fence()
        phase: str = step.action
        try:
            if step.action == "start":
                state["session"] = client.start(step.task or "")
            elif step.action == "submit":
                # Keep provenance in Cloud only, never in the provider tool payload.
                client.submit(
                    state["session"], [{"id": r["id"], "data": r["data"]} for r in results]
                )
                if scoped or terms:
                    for result in accepted:
                        if isinstance(result.data, SearchResult):
                            state["degraded"] = result.data.degraded
                        elif (
                            formal
                            and terms
                            and isinstance(result.data, (DirectoryResult, WindowResult))
                        ):
                            data = result.data
                            known = (
                                bool(data.terms) and len(data.terms) == data.total
                                if isinstance(data, DirectoryResult)
                                else bool(data.window)
                                and all(
                                    "unknown"
                                    not in (p.manual_excerpt, p.featured_media, p.categories)
                                    for p in data.window
                                )
                            )
                            state["catalog_complete"] = (
                                state.get("catalog_complete", True) and known
                            )
                        elif formal and recent and isinstance(result.data, RecentResult):
                            state["complete_inputs"] = bool(result.data.posts) and all(
                                "unknown" not in (p.manual_excerpt, p.featured_media, p.categories)
                                for p in result.data.posts
                            )
                        elif isinstance(result.data, ReadResult) and not reader:
                            state["article_scope"] = [a.scope_label() for a in result.data.articles]
                if listed and isinstance(accepted[0].data, ReadResult):
                    state["listed_reads"] = state.get("listed_reads", 0) + 1
                if (formal or (grant and grant.rehearsal_credits is not None)) and state["read"]:
                    complete = (
                        bool(state.get("next_offsets")) and not any(state["next_offsets"].values())
                        if reader
                        else all(
                            a["text"].strip() and not a["truncated"]
                            for a in results[0]["data"]["articles"]
                        )
                    )
                    state["complete_inputs"] = (
                        bool(state["receipts"])
                        and complete
                        and (
                            (not state["queries"] or state.get("read_hit"))
                            if listed
                            else bool(state["hits"])
                        )
                    )
                if formal and terms:
                    # Catalog results cannot substitute for an unfulfilled search or partial read.
                    state["complete_inputs"] = (
                        not state.get("declined")
                        and state.get("catalog_complete", True)
                        and (
                            bool(state["read"] and state.get("complete_inputs"))
                            if state["queries"] or (listed and state["read"])
                            else bool(state.get("catalog_complete"))
                        )
                    )
                state["seen"].extend(r.id for r in accepted)
                state["receipts"].append(receipt)
                state.update(status="running", calls=[])
            else:
                event = client.poll(state["session"], submitted=tuple(state["seen"]))
                if event["status"] == "waiting":
                    phase = "validate_calls"
                    try:
                        calls = _pending(
                            state, event["calls"], terms=terms, recent=recent, reader=reader
                        )
                    except _OutsideScope as denied:
                        phase = "decline_read"
                        cid = denied.args[0]
                        fence()
                        sending = True
                        client.submit(
                            state["session"], [{"id": cid, "data": {"error": "outside_scope"}}]
                        )
                        state["seen"].append(cid)
                        state.update(declined=True, complete_inputs=False)
                    else:
                        state.update(status="waiting", calls=calls)
                    for call in state["calls"]:
                        if call["name"] == "search_articles":
                            state["search_fingerprint"] = _search_fingerprint(
                                settings, run.site_id, call["input"]["query"]
                            )
                            call["search_key"] = "managed-search-" + uuid4().hex
                elif event["status"] == "succeeded":
                    phase = "validate_answer"
                    answer = event["answer"]
                    if not isinstance(answer, str) or not answer.strip() or len(answer) > 4000:
                        raise ValueError("Invalid answer")
                    if scoped or reader or "recent_count" in state:
                        answer = _scoped_answer(state, answer)
                        if len(answer) > 4000:
                            raise ValueError("Exceeded delivery limit")
                    state.update(status="succeeded", answer=answer)
                elif event["status"] == "failed" and scoped:
                    code = event.get("code") or "agent_unavailable"
                    if code == "managed_poll_failed":
                        code = client.stop_once(state["session"])
                    state.update(status="failed", code=code, calls=[])
                elif event["status"] != "running":
                    raise ValueError("Agent stopped")
        except Exception as exc:
            # Never log validation exceptions: they may embed the original arguments.
            reason = "invalid"
            if phase == "validate_calls" and type(exc) is ValueError:
                reason = {
                    "Invalid batch scope": "dependent_batch",
                    "Reader call limit": "limit",
                    "Repeated event": "duplicate",
                    "Invalid list scope": "window",
                    "Invalid directory scope": "directory",
                    "Read outside search results": "unbound_read",
                    "Search limit": "search_limit",
                }.get(str(exc), "invalid")
            logging.getLogger(__name__).warning("managed_failure stage=%s reason=%s", phase, reason)
            code = "dispatch_unknown" if sending else "agent_unavailable"
            if scoped and state.get("session"):
                if client.stop_once(state["session"]) == "interrupt_unconfirmed":
                    code = "interrupt_unconfirmed"
            state.update(status="failed", code=code, calls=[])
        if sending:
            begin_sqlite_write(db)
            db.expire_all()
            locked = repo.get_run_for_update(rid)
            if not locked or locked.status != "running" or locked.cancel_requested_at:
                raise _reject()
            run = locked
            state.pop("sending")
        checkpoint = getattr(client, "checkpoint", None)
        if formal and callable(checkpoint) and state["status"] in {"running", "waiting"}:
            checkpoint(state)
        if state["status"] == "failed":
            repo.mark_run_failed(run, error_code=state["code"], error_message="Agent unavailable")
        elif state["status"] == "succeeded":
            repo.mark_run_succeeded(
                run,
                result_json={},
                provider_id=client.provider_id,
                model_id=client.model_id,
                instance_id="pilot",
                fallback_used=False,
            )
        if run.status != "running":
            if (
                run.status == "succeeded"
                and (run.policy_json or {}).get("signed_delivery")
                and state.get("complete_inputs")
            ):
                state["receipt_required"] = True
            else:
                state.pop("binding", None)
            state = {
                k: state[k]
                for k in (
                    "owner",
                    "status",
                    "answer",
                    "code",
                    "reader",
                    "recent",
                    "terms",
                    "listed_reader",
                    "complete_inputs",
                    "binding",
                    "receipt_required",
                )
                if k in state
            }
        _save(run, settings, state)
        db.commit()
        return _response(step, state)
