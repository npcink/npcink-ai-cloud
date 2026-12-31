"""Bind an existing tool receipt without exposing its contents."""

import hashlib
import json
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.core.models import SITE_STATUS_ACTIVE, RunRecord, Site, SiteKnowledgeSearchMetric
from app.domain.site_knowledge.contracts import (
    NATIVE_ARTICLES_SURFACE,
    SITE_KNOWLEDGE_CONTRACTS,
    SITE_KNOWLEDGE_SEARCH_ABILITY,
)


def binding_digest(parent: RunRecord, call_digest: str, child: RunRecord) -> str:
    # Consistency check against accidental cross-task reassignment, not a signature.
    fields = [
        "managed-search.v1",
        parent.site_id,
        parent.run_id,
        call_digest,
        child.run_id,
        child.account_id,
        child.idempotency_key,
        child.request_fingerprint,
    ]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def visible_search(
    session: Session, parent: RunRecord, *, since: datetime, until: datetime
) -> str | None:
    """Only for one exact, site-scoped CLI lookup. Never decrypt execution state."""
    now = datetime.now(UTC)
    policy = parent.policy_json
    if (
        not parent.account_id
        or parent.execution_kind != "managed_agent"
        or parent.ability_name != "npcink-cloud/managed-agent-pilot"
        or parent.profile_id != "managed-agent-pilot"
        or parent.contract_version != "pilot.v1"
        or parent.status not in {"running", "succeeded", "failed"}
        or parent.cancel_requested_at
        or parent.canceled_at
        or parent.result_purged_at
        or not parent.retention_expires_at
        or parent.retention_expires_at.replace(tzinfo=UTC) <= now
        or not isinstance(policy, dict)
    ):
        return None
    link = policy.get("managed_search")
    if not isinstance(link, dict):
        return None
    rid, call = link.get("run_id"), link.get("call_digest")
    if (
        not isinstance(rid, str)
        or not re.fullmatch("run_[0-9a-f]{32}", rid)
        or not isinstance(call, str)
        or not re.fullmatch("[0-9a-f]{64}", call)
        or not isinstance(link.get("binding_digest"), str)
    ):
        return None
    r, m = RunRecord, SiteKnowledgeSearchMetric
    child = session.scalar(
        select(r)
        .options(load_only(r.run_id, r.account_id, r.idempotency_key, r.request_fingerprint))
        .join(Site, Site.site_id == r.site_id)
        .join(m, m.run_id == r.run_id)
        .where(
            Site.status == SITE_STATUS_ACTIVE,
            Site.account_id == parent.account_id,
            r.account_id == parent.account_id,
            m.account_id == parent.account_id,
            r.run_id == rid,
            r.site_id == parent.site_id,
            m.site_id == parent.site_id,
            r.started_at >= since,
            r.started_at <= until,
            r.ability_name == SITE_KNOWLEDGE_SEARCH_ABILITY,
            r.contract_version == SITE_KNOWLEDGE_CONTRACTS[SITE_KNOWLEDGE_SEARCH_ABILITY],
            r.execution_kind == "knowledge",
            r.status == "succeeded",
            r.error_code.is_(None),
            r.cancel_requested_at.is_(None),
            r.canceled_at.is_(None),
            r.result_purged_at.is_(None),
            r.retention_expires_at > now,
            m.status == "succeeded",
            m.error_code.is_(None),
            m.intent == "site_search",
            m.max_results == 5,
            r.result_json["search_surface"].as_string() == NATIVE_ARTICLES_SURFACE,
            r.result_json["intent"].as_string() == "site_search",
            r.result_json["result_granularity"].as_string() == "document",
            r.result_json["write_posture"].as_string() == "suggestion_only",
            r.result_json["direct_wordpress_write"].as_boolean().is_(False),
            r.result_json["status"].as_string() == "ready",
        )
    )
    if (
        child is None
        or not re.fullmatch("managed-search-[0-9a-f]{32}", child.idempotency_key or "")
        or not re.fullmatch("[0-9a-f]{64}", child.request_fingerprint or "")
        or link["binding_digest"] != binding_digest(parent, call, child)
    ):
        return None
    return child.run_id
