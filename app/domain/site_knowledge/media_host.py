"""Trusted development host reconciliation. No HTTP entry, scheduler or provider calls."""

import json
import re
import sys
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from itertools import batched
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.models import (
    ProviderBudgetClaim,
    ProviderCallRecord,
    RunRecord,
    ServiceSetting,
    SiteKnowledgeChunk,
)
from app.domain.catalog.pricing import estimate_cny_text_cost
from app.domain.site_knowledge import media_projection
from app.domain.site_knowledge.contracts import SITE_KNOWLEDGE_SYNC_ABILITY
from app.domain.site_knowledge.index_budget import INDEX_INTENT, check_index_budget
from app.domain.site_knowledge.native_media import (
    MEDIA,
    MEDIA_INPUT_CAP,
    RECOVERY_PROOF,
    VL_SPACE_ID,
    _index,
    _manifest,
    _manifest_valid,
    _matches,
    _require,
    host_revision,
    image_attempt_key,
    image_recovery_proof,
    media_policy,
)
from app.domain.site_knowledge.repository import SiteKnowledgeRepository


def _budget_available(session: Session, run: RunRecord, cfg: dict[str, Any], intent: str) -> bool:
    # Advisory only. Actual dispatch
    # still requires the atomic provider + index reservation under its own lock.
    rates: tuple[Any, Any] = (cfg.get("query_price"), cfg.get("image_price"))
    if not all(type(v) in (float, int) and v > 0 for v in rates):
        return False
    cap = MEDIA_INPUT_CAP
    cost = estimate_cny_text_cost(
        NormalizedProviderUsage(cap, 0, cap, 0, 0),
        {
            "unit": "per_million_tokens_cny",
            "source": "operator_media_image",
            "revision": cfg.get("revision"),
            "price_input": max(rates),
        },
    ).amount_cny
    if cost is None:
        return False
    try:
        check_index_budget(session, run, Decimal(str(cost)), datetime.now(UTC), intent=intent)
    except ProviderExecutionError:
        return False
    return True


def _available_operations(
    session: Session,
    site: str,
    account: str | None,
    setting: ServiceSetting,
    pending: dict[int, str],
) -> dict[str, str]:
    cfg = setting.config_json or {}
    attempts = (setting.metadata_json or {}).get("image_attempts_v1", [])
    if not isinstance(attempts, list) or not all(isinstance(t, str) for t in attempts):
        return {}
    held = set(attempts)
    remaining = {
        str(k): op for k, op in pending.items() if image_attempt_key(cfg, str(k)) not in held
    }
    ready: dict[str, str] = {}
    available: dict[tuple[str | None, str | None, str], bool] = {}
    frozen = media_policy(cfg, "", 0)[MEDIA]["grant"]
    incremental = set(cfg.get("incremental_items", []))
    # Follow at most three proven pre-dispatch refusals. A lost host response
    # yields exactly the same next key, never a new image attempt identity.
    for depth in range(4):
        if not remaining:
            break
        next_ops = {}
        for batch in batched(remaining.items(), 500):
            runs = {
                run.idempotency_key: (run, claimed, called)
                for run, claimed, called in session.execute(
                    select(
                        RunRecord,
                        select(ProviderBudgetClaim.claim_id)
                        .where(ProviderBudgetClaim.run_id == RunRecord.run_id)
                        .exists(),
                        select(ProviderCallRecord.id)
                        .where(ProviderCallRecord.run_id == RunRecord.run_id)
                        .exists(),
                    ).where(
                        RunRecord.site_id == site,
                        RunRecord.idempotency_key.in_(["pixels_index_" + op for _, op in batch]),
                    )
                )
            }
            for k, op in batch:
                evidence = runs.get("pixels_index_" + op)
                if evidence is None:
                    ready[k] = op
                    continue
                run, claimed, called = evidence
                intent = "incremental" if k in incremental else "initial"
                if (
                    depth == 3
                    or claimed
                    or called
                    or not account
                    or run.account_id != account
                    or run.ability_name != SITE_KNOWLEDGE_SYNC_ABILITY
                    or run.status != "failed"
                    or run.error_code != "site_knowledge.index_budget_exhausted"
                    or run.finished_at is None
                    or run.cancel_requested_at is not None
                    or run.result_json is not None
                    or not isinstance(run.policy_json, dict)
                    or run.policy_json.get(INDEX_INTENT, intent) != intent
                ):
                    continue
                pin = {"digest": cfg["items"][k], "attachment_id": int(k), "grant": frozen}
                if not _matches(run, {MEDIA: pin}):
                    # Older rows without a server-generated proof need the exact full grant.
                    proof = run.policy_json.get(RECOVERY_PROOF)
                    saved = run.policy_json.get(MEDIA)
                    if (
                        not isinstance(saved, dict)
                        or not isinstance(saved.get("grant"), str)
                        or proof != image_recovery_proof(cfg, k, k in incremental)
                        or not _matches(run, {MEDIA: {**pin, "grant": saved["grant"]}})
                    ):
                        continue
                group = (run.subscription_id, run.plan_version_id, intent)
                if group not in available:
                    available[group] = _budget_available(session, run, cfg, intent)
                if available[group]:
                    token = sha256(f"media-budget:{site}:{op}:{run.run_id}".encode()).hexdigest()[
                        :32
                    ]
                    next_ops[k] = f"auto_{token}_{k}"
        remaining = next_ops
    return ready


def prior_digest(items: dict[str, str]) -> str:
    return sha256(json.dumps(items, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# Trusted stdin only. Legacy replacement messages retain their original wire bound.
MAX_DELTA_BYTES = 4 * 1024 * 1024


def _decode(raw: bytes) -> dict[str, Any]:
    _require(len(raw) <= MAX_DELTA_BYTES)
    value = json.loads(raw)
    _require(isinstance(value, dict) and ("changes" in value or len(raw) <= 16384))
    return value


def reconcile(settings: Settings, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Issue exact pins from the authorized host, never from a runtime request."""
    _require(
        settings.environment in {"development", "test"}
        and settings.site_knowledge_vector_backend in {"postgres_json", "zilliz_cloud"}
    )
    site, scope, expected = (snapshot[k] for k in ("site", "scope", "generation"))
    delta = "changes" in snapshot
    field = "changes" if delta else "items"
    fields = {"site", "scope", "generation", field, "prior_digest"}
    if delta:
        fields.add("target_digest")
        _require(
            isinstance(snapshot.get("target_digest"), str)
            and re.fullmatch("[a-f0-9]{64}", snapshot["target_digest"])
        )
    renew = "renew_fence" in snapshot
    if renew:
        fields.add("renew_fence")
        _require(snapshot["renew_fence"] is True)
    page = snapshot.get("discovery")
    if "discovery" in snapshot:
        fields.add("discovery")
        _require(
            isinstance(page, list)
            and len(page) == 2
            and all(type(n) is int and 0 <= n <= 2147483647 for n in page)
            and (not page[0] or page[1] <= page[0])
        )
    supplied: Any = snapshot.get(field)
    _require(
        set(snapshot) == fields
        and isinstance(snapshot["prior_digest"], str)
        and re.fullmatch("[a-f0-9]{64}", snapshot["prior_digest"])
        and isinstance(site, str)
        and isinstance(scope, str)
        and re.fullmatch("[a-f0-9]{64}", scope)
        and isinstance(supplied, dict)
        and _manifest_valid(
            {k: "0" * 64 if delta and v is None else v for k, v in supplied.items()},
            expected,
            allow_empty=True,
        )
    )
    with get_session(settings.database_url) as s:
        index = _index(s, site)
        cfg = _manifest(s, index)
        _require(cfg.get("host_sync_v1") == scope)
        generation = cfg["generation"]
        # The same locked grant supplies both the proof and the deletion loop.
        proof = prior_digest(cfg["items"])
        if expected != generation:
            # Recover a lost response without allowing an old request to mutate a newer grant.
            _require(expected == cfg.get("previous_generation"))
            return {
                "refresh": generation,
                "prior_digest": proof,
                "prior_ids": sorted(cfg["items"]),
            }
        _require(snapshot["prior_digest"] == proof)
        repo = SiteKnowledgeRepository(s)
        previous = cfg["items"]
        if delta:
            items = dict(previous)
            for key, digest in supplied.items():
                if digest is None:
                    _require(key in items)
                    del items[key]
                else:
                    items[key] = digest
            _require(prior_digest(items) == snapshot["target_digest"])
        else:
            items = supplied
        setting = s.get(ServiceSetting, index.site_id)
        if setting is None:
            raise ValueError("Missing media scope")
        # Only a continuous first descending scan can discover older initial items.
        # Never reclassify edits, new uploads, later sweeps, or legacy populated grants.
        history: set[str] = set()
        meta = setting.metadata_json or {}
        cursor = meta.get("initial_scan_before")
        first = cursor is None and not previous and "previous_generation" not in cfg
        if page is not None:
            before, after = page
            if (first and not before) or (cursor and before == cursor):
                if cursor:
                    history = {
                        k for k in items.keys() - previous.keys() if after <= int(k) < before
                    }
                setting.metadata_json = {
                    **meta,
                    "initial_scan_before": after,
                    # Only a no-op page can lose its reply without a generation proof.
                    "initial_scan_retry": page
                    if items == previous and after and not renew
                    else None,
                }
            elif cursor or first:
                if items != previous or renew or meta.get("initial_scan_retry") != page:
                    setting.metadata_json = {
                        **meta,
                        "initial_scan_before": 0,
                        "initial_scan_retry": None,
                    }
        elif cursor and items != previous:
            setting.metadata_json = {**meta, "initial_scan_before": 0, "initial_scan_retry": None}
        if renew:
            _require(bool(previous) and items == previous)
        epochs = cfg.get("host_epochs", {})
        changed: set[int] = set()
        if items != previous or renew:
            for key, old in previous.items():
                if items.get(key) != old:
                    changed.add(int(key))
                    repo.delete_source_index(
                        site_id=index.site_id, source_type="media", source_id=int(key)
                    )
            revised = host_revision(cfg, items)
            if cursor is not None or (first and page and page[0]):
                # Even an empty first discovery window starts the scan. Only proven
                # older additions on its continuous tail can still be initial.
                additions = items.keys() - previous.keys()
                revised["incremental_items"] = sorted(
                    (set(revised["incremental_items"]) | additions) - history
                )
            setting.config_json = revised
            generation = setting.config_json["generation"]
            epochs = setting.config_json["host_epochs"]
        current = {
            str(k): digest
            for k, digest in s.execute(
                select(SiteKnowledgeChunk.source_id, SiteKnowledgeChunk.content_hash).where(
                    SiteKnowledgeChunk.site_id == index.site_id,
                    SiteKnowledgeChunk.source_type == "media",
                    SiteKnowledgeChunk.chunk_index == 0,
                    SiteKnowledgeChunk.embedding_model == VL_SPACE_ID,
                )
            )
        }
        pending = {
            int(k): f"auto_{epochs.get(k, generation)}_{k}"
            for k, v in items.items()
            if current.get(k) != v
        }
        media_projection.commit_changes(s, settings, index, changed)
        if not pending or settings.commercial_emergency_stop:
            return {"generation": generation, "missing": {}, "blocked": len(pending)}
        # SQL revocation survives projection failure. Do not consume a fresh
        # operation key while the replacement is still awaiting repair.
        index = _index(s, site)
        current_grant = _manifest(s, index)
        _require(current_grant.get("host_sync_v1") == scope)
        _require(current_grant["generation"] == generation and current_grant["items"] == items)
        try:
            media_projection.ready(s, settings, index, items)
        except ProviderExecutionError:
            return {"generation": generation, "missing": {}, "blocked": len(pending)}
        ready = _available_operations(s, site, index.account_id, setting, pending)
        return {"generation": generation, "missing": ready, "blocked": len(pending) - len(ready)}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(MAX_DELTA_BYTES + 1)
        print(json.dumps(reconcile(get_settings(), _decode(raw))))
    except Exception:
        raise SystemExit("Media host reconciliation unavailable") from None
