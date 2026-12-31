"""Host-only offline rehearsal. Never a reservation or permission for real dispatch."""

from dataclasses import dataclass
from math import isfinite

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.models import ProviderConnection
from app.core.secrets import decrypt_provider_connection_secret
from app.domain.provider_connections.zhipu_account import ACCOUNT, revision, stored_account
from app.domain.runtime.errors import RuntimeErrorBase
from app.domain.runtime.provider_budget import ProviderBudgetService


@dataclass(frozen=True, slots=True)
class ReplayGrant:
    site_id: str
    account_revision: str
    # Host attests the exact one-use mock, model, agent and environment tested.
    tested_scope: tuple[str, ...]
    quote_revision: str
    task_cny: float
    rehearsal_credits: int | None = None
    signed_delivery: bool = False

    def check(
        self, db: Session, settings: Settings, site: str, scope: tuple[str, ...]
    ) -> tuple[str, ...]:
        denied = RuntimeErrorBase(403, "managed_agent.account_unavailable", "Account unavailable")
        row = db.get(ProviderConnection, ACCOUNT)
        if (
            settings.environment not in {"development", "test"}
            or (self.signed_delivery and self.rehearsal_credits is None)
            or self.site_id != site
            or self.tested_scope != scope
            or not isinstance(self.quote_revision, str)
            or not self.quote_revision.strip()
            or type(self.task_cny) not in (float, int)
            or not 0 <= self.task_cny <= 1e9
            or row is None
            or not stored_account(row)
            or not row.enabled
            or row.status != "ready"
            or row.last_error_code
            or not row.secret_ciphertext
            or revision(row) != self.account_revision
        ):
            raise denied
        try:
            if not decrypt_provider_connection_secret(row.secret_ciphertext, settings=settings):
                raise denied
        except RuntimeError:
            raise denied from None
        if self.rehearsal_credits is not None:
            # The initial atomic claim already covers subsequent polls and tool returns.
            if settings.environment != "test" or db.get_bind().dialect.name != "sqlite":
                raise denied
            return (
                *scope,
                self.account_revision,
                self.quote_revision,
                str(self.task_cny),
                str(self.rehearsal_credits),
                *(["signed_delivery"] if self.signed_delivery else []),
            )
        # Read the existing UTC day/month projection, including current reservations.
        # Never reserve or settle synthetic costs against the actual account.
        view = ProviderBudgetService().admin_projection(session=db)
        periods = {
            item["period_kind"]: item["remaining_cost_cny"]
            for item in view["items"]
            if item["provider_id"] == ACCOUNT
        }
        if (
            ACCOUNT in view["missing_provider_ids"]
            or periods.keys() != {"day", "month"}
            or any(not isfinite(value) or value < self.task_cny for value in periods.values())
        ):
            raise RuntimeErrorBase(403, "managed_agent.budget_unavailable", "Budget unavailable")
        return (*scope, self.account_revision, self.quote_revision, str(self.task_cny))
