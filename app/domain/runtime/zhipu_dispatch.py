"""One pre-approved development task. Not a route, replay switch or source of spending authority."""

from datetime import UTC, datetime
from math import isfinite

import httpx
from sqlalchemy.orm import Session

from app.adapters.providers.zhipu_managed import _id, _require, _ZhipuSession
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.config import Settings
from app.core.db import begin_sqlite_write, get_session
from app.core.models import ProviderConnection, RunRecord, Site
from app.core.runtime_config import production_runtime_enabled
from app.core.secrets import decrypt_provider_connection_secret, decrypt_runtime_execution_input
from app.core.security import RequestAuthContext
from app.domain.commercial.currency import cny_amount
from app.domain.provider_connections.zhipu_account import ACCOUNT, ORIGIN, revision, stored_account
from app.domain.runtime.managed_agent import ABILITY, Step, _digest, _save, advance
from app.domain.runtime.provider_budget import NativeTextBudgetAttempt, ProviderBudgetService


class ZhipuManaged(_ZhipuSession):
    """Fixed-origin transport. The trusted host must commit the bound reservation first."""

    provider_id = ACCOUNT

    def __init__(
        self,
        *,
        settings: Settings,
        run_id: str,
        site_id: str,
        agent_id: str,
        environment_id: str,
        approved_task: str | None,
        account_revision: str,
        max_cny: float,
    ) -> None:
        _require(type(max_cny) in (float, int) and isfinite(max_cny) and max_cny > 0)
        _require(
            (approved_task is None and settings.managed_binding is not None)
            or (
                isinstance(approved_task, str)
                and bool(approved_task.strip())
                and len(approved_task) <= 1000
            )
        )
        self._settings = settings
        self._run_id = run_id
        self._site = site_id
        self._revision = account_revision
        self._limit = max_cny
        self._task_hash = _digest(approved_task)
        self._init_session(
            agent_id,
            environment_id,
            approved_task or "",
            httpx.HTTPTransport(retries=0, trust_env=False),
        )
        self._http.event_hooks["request"].append(self._authorize)

        if settings.managed_binding is not None:
            self._trial_id = _digest(["daily.v1", run_id, settings.managed_binding.model_dump()])

    def resume(self, run: RunRecord, state: dict) -> None:
        if self._settings.managed_binding is None:
            return
        if not run.request_fingerprint:
            raise ValueError("Missing task fingerprint")
        self._task_hash = run.request_fingerprint
        _require((run.policy_json or {}).get("zhipu_dispatch") == self.dispatch_tag)
        if run.status == "running" and state.get("session"):
            self._sid = _id(state["session"], self.session_prefix)
            self._sent = set(state["seen"])
            if state.get("event_anchor"):
                self._anchors[self._sid] = _id(state["event_anchor"])

    def checkpoint(self, state: dict) -> None:
        if self._settings.managed_binding is not None:
            state["event_anchor"] = self._anchors.get(self._sid)

    @property
    def dispatch_tag(self) -> str:
        return _digest(
            [
                self._run_id,
                self._site,
                self._task_hash,
                self.session_scope,
                self._revision,
                self._limit,
            ]
        )

    def reserve(self, db: Session, run: RunRecord) -> None:
        """Called by a trusted host inside its start transaction, never by a public request."""
        site = db.get(Site, run.site_id)
        if not site or site.status != "active" or not site.account_id:
            raise ValueError("managed_dispatch_unavailable")
        if not run.account_id:
            run.account_id = site.account_id
        self._eligible(db, run)
        _require(not (run.policy_json or {}).get("zhipu_dispatch"))
        budget = ProviderBudgetService()
        attempt = NativeTextBudgetAttempt(ACCOUNT, self.model_id, self._agent, 0)
        receipt = budget._claim_native(
            db,
            run,
            ACCOUNT,
            None,
            budget._native_key(run, attempt),
            self.dispatch_tag,
            lambda: float(cny_amount(self._limit)),
        )
        _require(not receipt.replayed and len(receipt.claim_ids) == 2)
        run.policy_json = {**(run.policy_json or {}), "zhipu_dispatch": self.dispatch_tag}

    def finish_waiting(self) -> None:
        """The grant is gone. Fail only its local tool wait, never infer provider settlement."""
        cfg = self._settings
        with get_session(cfg.database_url) as db:
            begin_sqlite_write(db)
            repo = RuntimeRepository(db)
            run = repo.get_run_for_update(self._run_id)
            if (
                not run
                or run.status != "running"
                or run.site_id != self._site
                or run.ability_name != ABILITY
                or run.execution_kind != "managed_agent"
                or (run.policy_json or {}).get("zhipu_dispatch") != self.dispatch_tag
                or run.cancel_requested_at
                or run.canceled_at
                or run.result_purged_at
                or not run.retention_expires_at
                or run.retention_expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)
            ):
                return
            state = decrypt_runtime_execution_input(run.execution_input_ciphertext, settings=cfg)
            if (
                state.get("binding") != _digest(self.session_scope)
                or state.get("status") != "waiting"
                or not state.get("calls")
                or "sending" in state
                or state.get("receipt_required")
            ):
                return
            code = "managed_tool_window_closed"
            repo.mark_run_failed(
                run, error_code=code, error_message="Approval closed awaiting tool result"
            )
            _save(run, cfg, dict(owner=state["owner"], status="failed", code=code))
            db.commit()

    def _eligible(
        self, db: Session, run: RunRecord, *, delivery: bool = False
    ) -> ProviderConnection:
        cfg = self._settings
        _require(
            cfg.environment == "development"
            and not production_runtime_enabled()
            and not cfg.commercial_emergency_stop
        )
        now = datetime.now(UTC)
        _require(
            run.run_id == self._run_id
            and "replay_claims" not in (run.policy_json or {})
            and run.site_id == self._site
            and run.ability_name == ABILITY
            and run.execution_kind == "managed_agent"
            and run.request_fingerprint == self._task_hash
            and run.status == ("succeeded" if delivery else "running")
            and not run.cancel_requested_at
            and not run.canceled_at
            and not run.result_purged_at
            and run.retention_expires_at is not None
            and run.retention_expires_at.replace(tzinfo=UTC) > now
            and 0 <= (now - run.started_at.replace(tzinfo=UTC)).total_seconds() < 120
        )

        site = db.get(Site, self._site)
        row = db.get(ProviderConnection, ACCOUNT)
        if not site or not row:
            raise ValueError("managed_dispatch_unavailable")
        _require(
            bool(run.account_id) and run.account_id == site.account_id and site.status == "active"
        )
        _require(
            stored_account(row)
            and row.enabled
            and row.status == "ready"
            and not row.last_error_code
            and revision(row) == self._revision
        )
        return row

    def poll(self, session_id: str, *, submitted: tuple[str, ...] = ()) -> dict:
        _require(bool(self._sid) and session_id == self._sid)
        return super().poll(session_id, submitted=submitted)

    def check_dispatch(
        self, db: Session, run: RunRecord, *, delivery: bool = False
    ) -> ProviderConnection:
        """Recheck permission and budget before releasing cached tools or sending HTTP."""
        row = self._eligible(db, run, delivery=delivery)
        now = datetime.now(UTC)
        _require((run.policy_json or {}).get("zhipu_dispatch") == self.dispatch_tag)
        budget = ProviderBudgetService()
        limits = budget.native_limits(db, (ACCOUNT,))[0][ACCOUNT]
        attempt = NativeTextBudgetAttempt(ACCOUNT, self.model_id, self._agent, 0)
        key = budget._native_key(run, attempt)
        ids = tuple(budget._claim_id(key, period, self.dispatch_tag) for period in ("day", "month"))
        counters, claims = budget._lock_claims(db, ids)
        _require(budget._validate_native_pair(run, attempt, key, counters, claims) == "claimed")
        for claim in claims:
            counter = counters[claim.scope_key]
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            if claim.period_kind == "month":
                start = start.replace(day=1)
            limit = limits["monthly_cny" if claim.period_kind == "month" else "daily_cny"]
            _require(
                counter.period_start_at.replace(tzinfo=UTC) == start
                and claim.account_class == limits["account_class"]
                and claim.reserved_cost == self._limit
                and self._limit <= counter.reserved_cost <= float(limit)
            )
        return row

    def _authorize(self, request: httpx.Request) -> None:
        # Never pass credentials to another origin, proxy, redirect or a replay transport.
        target = str(request.url)
        _require(target.startswith(ORIGIN + "sessions/") or target == ORIGIN + "sessions")
        _require(request.method in {"GET", "POST"})
        cfg = self._settings
        _require(
            cfg.environment == "development"
            and not production_runtime_enabled()
            and not cfg.commercial_emergency_stop
        )
        with get_session(cfg.database_url) as db:
            run = db.get(RunRecord, self._run_id)
            if run is None:
                raise ValueError("managed_dispatch_unavailable")
            row = self.check_dispatch(db, run)
            token = decrypt_provider_connection_secret(row.secret_ciphertext, settings=cfg)
            _require(
                bool(token)
                and token.isascii()
                and token.isprintable()
                and not any(c.isspace() for c in token)
            )
            request.headers["Authorization"] = "Bearer " + token


def trusted_step(
    settings: Settings,
    adapter: ZhipuManaged,
    auth: RequestAuthContext,
    step: Step,
    delivery_credits: int,
) -> dict:
    """Execute one step from a trusted Cloud host; never mount on the public router.

    The adapter instance is constructed for one run with its account revision and
    CNY cap. ``advance`` calls ``reserve`` before the first provider POST.
    """
    return advance(settings, adapter, auth, step, None, delivery_credits=delivery_credits)
