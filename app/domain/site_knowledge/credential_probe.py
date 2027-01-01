"""One operator-confirmed VL sample during account rotation, never a site grant."""

from hashlib import sha256
from io import BytesIO
from time import monotonic_ns
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.providers.siliconflow import MediaEmbeddingUsage
from app.adapters.repositories.commercial_service_audit_repository import (
    CommercialServiceAuditRepository,
)
from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import ProviderBudgetClaim, RunRecord, ServiceSetting
from app.domain.commercial.audit_context import ServiceAuditContext
from app.domain.runtime.provider_budget import (
    SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET,
    VL_CREDENTIAL_PROBE,
    ProviderBudgetService,
)
from app.domain.site_knowledge.article_embedding import account_revision, is_source_binding
from app.domain.site_knowledge.delivery_settings import DeliveryConflict, _view
from app.domain.site_knowledge.native_media import (
    NEW_MEDIA_POLICY,
    PREFIX,
    _thumbnail,
    media_route,
)
from app.domain.site_knowledge.vector_profile_contract import VL_DIMENSIONS, VL_MODEL


class CredentialProbe(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    kind: Literal["text", "image"]
    max_cost_cny: float = Field(gt=0, le=0.09)
    confirmed: bool


def _sample(kind: str) -> str | dict[str, str]:
    if kind == "text":
        return PREFIX + "A blue square."
    buf = BytesIO()
    with Image.new("RGB", (256, 256), "blue") as image:
        image.save(buf, format="JPEG")
    return {"image": "data:image/jpeg;base64," + _thumbnail(buf.getvalue())}


def _current(db: Session, settings: Settings, probe: CredentialProbe) -> str:
    # Same lock order as delivery edits; never hold locks during network I/O.
    begin_sqlite_write(db)
    db.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, with_for_update=True)
    db.get(ServiceSetting, NEW_MEDIA_POLICY, with_for_update=True)
    view, source = _view(db, settings, lock=True)
    policy = view["media"]
    if (view["blocked"] or not policy["enabled"] or policy["blocked"] != "account_changed"
            or policy["revision"] != probe.revision or not source):
        raise DeliveryConflict
    return account_revision(source)


def _audit(db: Session, ctx: ServiceAuditContext, outcome: str, data: dict[str, Any]) -> int:
    return CommercialServiceAuditRepository(db).record_service_audit_event(
        account_id=None, site_id=None, key_id=None, subscription_id=None, plan_id=None,
        plan_version_id=None, scope_kind="service_setting", scope_id=NEW_MEDIA_POLICY,
        event_kind="site_knowledge.credential_probe", outcome=outcome,
        method=ctx.method, path=ctx.path, trace_id=ctx.trace_id,
        idempotency_key=ctx.idempotency_key, actor_kind=ctx.actor_kind, actor_ref=ctx.actor_ref,
        payload_json=dict(data),
    ).id


def probe_credential(
    settings: Settings, probe: CredentialProbe, audit: ServiceAuditContext,
) -> dict[str, Any]:
    if not probe.confirmed or not audit.idempotency_key:
        raise DeliveryConflict
    sample = _sample(probe.kind)
    # One dispatch per operation key, even if a replay changes the requested modality.
    run = RunRecord(
        run_id="vl_probe_" + sha256(audit.idempotency_key.encode()).hexdigest(),
        execution_kind="embedding",
        site_id="admin-capability-probe",
        ability_name=VL_CREDENTIAL_PROBE,
        profile_id=VL_CREDENTIAL_PROBE,
        policy_json={"input_kind": probe.kind},
    )
    with get_session(settings.database_url) as db:
        account = _current(db, settings, probe)
        policy = db.get_one(ServiceSetting, NEW_MEDIA_POLICY)
        # Use the operator's frozen tariff, not the old site's authorization.
        cfg = dict(policy.config_json or {})
        # This endpoint is only for legacy pins, never a route-change override.
        if is_source_binding(cfg.get("account_revision")):
            raise DeliveryConflict
        row, adapter, quote = media_route(
            db, settings, cfg, account=account, image=probe.kind == "image",
        )
        settle = ProviderBudgetService().claim_media_input(db, run, quote, probe.revision)
        reserved = db.scalars(select(ProviderBudgetClaim.reserved_cost).where(
            ProviderBudgetClaim.run_id == run.run_id, ProviderBudgetClaim.period_kind == "day",
        )).one()
        if reserved > probe.max_cost_cny:
            raise DeliveryConflict  # rollback both periods before sending
        data: dict[str, Any] = {
            "run_id": run.run_id, "kind": probe.kind, "revision": probe.revision,
            "connection_id": row.connection_id, "model": VL_MODEL, "reserved_cny": reserved,
            "max_cost_cny": probe.max_cost_cny, "price_revision": quote["revision"],
        }
        _audit(db, audit, "started", data)
        db.commit()
        started = monotonic_ns()
        error = ""
        usage = None
        try:
            _, usage = adapter.embed_media(sample)
        except ProviderExecutionError as exc:
            error, usage = exc.error_code, exc.reported_usage
        except Exception:
            error = "delivery.probe_failed"
        data["latency_ms"] = (monotonic_ns() - started) // 1_000_000
        if isinstance(usage, MediaEmbeddingUsage):
            data.update(text_tokens=usage.prompt_tokens, image_tokens=usage.image_tokens)
        db.expire_all()
        try:
            _current(db, settings, probe)
        except DeliveryConflict:
            error = error or "delivery.probe_stale"
        with settle(usage) as proof:
            amount = proof.estimate.amount_cny if proof.estimate else None
            if amount is None:
                error = error or "delivery.usage_missing"
            data.update(actual_cny=amount, error_code=error, ok=not error,
                        dimensions=None if error else VL_DIMENSIONS)
            data["audit_id"] = _audit(db, audit, "error" if error else "succeeded", data)
        db.commit()
        return data
