from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from app.core.db import get_session
from app.core.models import CustomerJourneyEvent


class CustomerJourneyService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def cleanup_expired_events(
        self,
        *,
        retention_days: int = 180,
        now: datetime | None = None,
    ) -> dict[str, object]:
        current_time = (now or datetime.now(UTC)).astimezone(UTC)
        bounded_days = min(180, max(1, int(retention_days or 180)))
        cutoff_at = current_time - timedelta(days=bounded_days)
        with get_session(self.database_url) as session:
            result = session.execute(
                delete(CustomerJourneyEvent).where(CustomerJourneyEvent.received_at < cutoff_at)
            )
            session.commit()
        return {
            "purged_events": int(getattr(result, "rowcount", 0) or 0),
            "retention_days": bounded_days,
            "cutoff_at": cutoff_at.isoformat().replace("+00:00", "Z"),
        }
