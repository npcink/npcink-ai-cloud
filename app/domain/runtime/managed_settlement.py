"""Managed-task settlement via existing CNY and credit ledgers. No public API."""

from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy.orm import Session

from app.adapters.providers.base import ProviderExecutionError
from app.adapters.repositories.commercial_credit_repository import CommercialCreditRepository
from app.adapters.repositories.commercial_subscription_queries import CommercialSubscriptionQueries
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import ProviderBudgetClaim, RunRecord, Site
from app.core.runtime_config import production_runtime_enabled
from app.core.secrets import decrypt_runtime_execution_input
from app.core.security import RequestAuthContext
from app.domain.catalog.pricing import CnyTextCostEstimate
from app.domain.commercial.credits import record_credit_ledger_component
from app.domain.commercial.currency import cny_amount
from app.domain.commercial.service import CommercialService
from app.domain.provider_connections.zhipu_account import ACCOUNT
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService


def _isolated(settings: Settings, db: Session) -> None:
    if settings.environment != "test" or db.get_bind().dialect.name != "sqlite":
        raise RuntimeErrorBase(403, "managed_agent.disabled", "Offline rehearsal only")


def reserve(
    settings: Settings,
    db: Session,
    run: RunRecord,
    model: str,
    tag: str,
    amount: float,
    credits: int,
) -> None:
    _isolated(settings, db)
    site = db.get(Site, run.site_id)
    repo = CommercialSubscriptionQueries(db)
    sub = repo.get_runtime_subscription(site.account_id) if site and site.account_id else None
    if (
        not sub
        or sub.status not in {"active", "trialing"}
        or type(credits) is not int
        or not 0 < credits <= 10000
    ):
        raise RuntimeErrorBase(403, "managed_agent.disabled", "Invalid rehearsal")
    run.account_id, run.subscription_id, run.plan_version_id = (
        sub.account_id,
        sub.subscription_id,
        sub.plan_version_id,
    )
    budget = ProviderBudgetService()
    attempt = NativeTextBudgetAttempt(ACCOUNT, model, "pilot", 0)
    key = budget._native_key(run, attempt)
    try:
        receipt = budget._claim_native(
            db, run, ACCOUNT, None, key, tag, lambda: float(cny_amount(amount))
        )
    except (ValueError, ProviderExecutionError):
        raise RuntimeErrorBase(
            403, "managed_agent.budget_unavailable", "Budget unavailable"
        ) from None
    if receipt.replayed:
        raise RuntimeErrorBase(409, "managed_agent.invalid_step", "Already reserved")
    run.policy_json = {
        **(run.policy_json or {}),
        "replay_claims": list(receipt.claim_ids),
        "replay_tag": tag,
        "replay_model": model,
        "replay_credits": credits,
    }


def reconcile(
    settings: Settings,
    run_id: str,
    *,
    actual_cny: float | None,
    accepted_answer_sha256: str | None = None,
) -> None:
    """Host supplies independent synthetic cost and optional reviewed delivery receipt."""
    with get_session(settings.database_url) as db:
        _isolated(settings, db)
        begin_sqlite_write(db)
        repo = RuntimeRepository(db)
        run = repo.get_run_for_update(run_id)
        if (
            not run
            or run.execution_kind != "managed_agent"
            or run.status not in {"failed", "succeeded"}
            or not (run.policy_json or {}).get("replay_claims")
        ):
            raise ValueError("Not a terminal rehearsal")
        policy = run.policy_json or {}
        budget = ProviderBudgetService()
        attempt = NativeTextBudgetAttempt(ACCOUNT, policy["replay_model"], "pilot", 0)
        amount = None if actual_cny is None else float(cny_amount(actual_cny))
        with budget._native_settlement(
            session=db,
            run=run,
            attempt=attempt,
            dispatch_key=budget._native_key(run, attempt),
            quote_tag=policy["replay_tag"],
            claim_ids=tuple(policy["replay_claims"]),
            tokens=(0, 0),
            price_dispatch=lambda: CnyTextCostEstimate(
                amount, "managed_replay_unknown" if amount is None else "managed_replay"
            ),
        ) as proof:
            if proof.replayed:
                claim = db.get(ProviderBudgetClaim, proof.day_claim_id)
                if (
                    not claim
                    or claim.actual_cost != amount
                    or not repo.get_native_budget_call(run_id, proof.day_claim_id)
                ):
                    raise ValueError("Conflicting or incomplete provider receipt")
            else:
                call = repo.record_provider_call(
                    run_id=run_id,
                    provider_id=ACCOUNT,
                    model_id=attempt.model_id,
                    instance_id="pilot",
                    region="offline",
                    latency_ms=0,
                    tokens_in=0,
                    tokens_out=0,
                    cost=0,
                    retry_count=0,
                    fallback_used=False,
                    error_code=run.error_code,
                )
                CommercialService(
                    settings.database_url, settings=settings
                ).record_provider_call_usage(
                    session=db, run=run, provider_call=call, native_settlement=proof
                )
        if accepted_answer_sha256 and not policy.get("signed_delivery"):
            record_delivery(settings, db, run, accepted_answer_sha256)
        db.commit()


def authorize_delivery_fee(
    settings: Settings,
    db: Session,
    auth: RequestAuthContext,
    credits: int,
    *,
    parent: RunRecord | None = None,
) -> dict[str, str]:
    """Check the existing subscription before dispatch and under lock at signed delivery."""
    if (
        settings.environment != "development"
        or production_runtime_enabled()
        or settings.commercial_emergency_stop
        or type(credits) is not int
        or credits != 5
    ):
        raise RuntimeErrorBase(403, "managed_agent.disabled", "Invalid development fee")
    if parent is not None:
        if not parent.account_id:
            raise RuntimeErrorBase(403, "managed_agent.disabled", "Missing account")
        CommercialCreditRepository(db).lock_runtime_credit_account(parent.account_id)
    decision = CommercialService(
        settings.database_url, settings=settings
    ).authorize_runtime_request(
        session=db,
        site_id=auth.site_id,
        ability_family="text",
        channel="wordpress",
        execution_kind="managed_agent",
        execution_tier="cloud",
        data_classification="internal",
        trace_id=auth.trace_id,
        idempotency_key=auth.idempotency_key,
        request_kind="delivery" if parent else "execute",
        estimated_ai_credits=credits,
        run_id=parent.run_id if parent else None,
    )
    budget = decision["ai_credit_budget"]
    if not isinstance(budget, dict) or (
        budget["package_limit"] > 0 and budget["remaining_before_request"] < credits
    ):
        raise RuntimeErrorBase(403, "managed_agent.disabled", "Insufficient credits")
    ids = {k: str(decision[k]) for k in ("account_id", "subscription_id", "plan_version_id")}
    if parent and any(getattr(parent, k) != v for k, v in ids.items()):
        raise RuntimeErrorBase(403, "managed_agent.disabled", "Subscription changed")
    return ids


def record_delivery(
    settings: Settings,
    db: Session,
    run: RunRecord,
    accepted_answer_sha256: str,
    *,
    auth: RequestAuthContext | None = None,
) -> bool:
    """Use the locked parent and frozen price, never a tool charge or provider quote."""
    policy = run.policy_json or {}
    formal = auth is not None
    if formal:
        if (
            not policy.get("zhipu_dispatch")
            or not policy.get("signed_delivery")
            or policy.get("replay_claims")
            or settings.environment != "development"
        ):
            return False
    else:
        _isolated(settings, db)
    run_id = run.run_id
    if (
        accepted_answer_sha256
        and run.execution_kind == "managed_agent"
        and (formal or policy.get("replay_claims"))
        and run.account_id
        and run.status == "succeeded"
        and not run.cancel_requested_at
        and not run.canceled_at
        and not run.result_purged_at
        and run.retention_expires_at
        and run.retention_expires_at.replace(tzinfo=UTC) > datetime.now(UTC)
    ):
        state = decrypt_runtime_execution_input(run.execution_input_ciphertext, settings=settings)
        answer = state.get("answer")
        site = db.get(Site, run.site_id)
        if (
            site
            and site.status == "active"
            and site.account_id == run.account_id
            and state.get("complete_inputs") is True
            and isinstance(answer, str)
            and sha256(answer.encode()).hexdigest() == accepted_answer_sha256
        ):
            credits = policy["delivery_credits" if formal else "replay_credits"]
            if auth is not None:
                authorize_delivery_fee(settings, db, auth, credits, parent=run)
            entry = record_credit_ledger_component(
                repository=CommercialCreditRepository(db),
                account_id=run.account_id,
                site_id=run.site_id,
                subscription_id=run.subscription_id,
                plan_version_id=run.plan_version_id,
                run_id=run_id,
                provider_call_id=None,
                component=dict(
                    source_type="managed_agent_delivery",
                    ai_credits=credits,
                    quantity=1,
                    unit="task",
                    rate=credits,
                    rate_unit="credits/task",
                ),
                source_id=run_id,
                idempotency_key=f"managed_delivery:{run_id}",
                metadata_json={"execution_kind": "managed_agent"}
                if formal
                else {"offline_replay": True},
            )
            if formal:
                CommercialService(settings.database_url, settings=settings).allocate_runtime_credit(
                    CommercialCreditRepository(db), entry
                )
            return entry is not None
    return False
