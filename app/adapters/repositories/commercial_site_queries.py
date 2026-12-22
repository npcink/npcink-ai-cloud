from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.elements import ColumnElement

from app.core.models import (
    SITE_STATUS_ARCHIVED,
    PrincipalSiteBinding,
    ServiceSetting,
    Site,
    SiteAccountBinding,
    SiteApiKey,
)


def commercial_site() -> ColumnElement[bool]:
    """Exclude only server-backed index rows, never a provisioned or bound site.

    Disabled grants still identify storage. This is not a runtime authorization check.
    """
    source = aliased(Site)
    cfg = ServiceSetting.config_json
    article = and_(
        ServiceSetting.setting_kind == "native_article_reader",
        cfg["index"].as_string() == Site.site_id,
        cfg["site_id"].as_string() == source.site_id,
        Site.metadata_json["article_source_site"].as_string() == source.site_id,
    )
    media = and_(
        ServiceSetting.setting_kind == "native_media_pixels.v1",
        ServiceSetting.setting_id == Site.site_id,
        Site.metadata_json["media_source_site"].as_string() == source.site_id,
    )
    storage = (
        select(1)
        .select_from(source)
        .join(ServiceSetting, or_(article, media))
        .where(source.account_id == Site.account_id, source.site_id != Site.site_id)
        .correlate(Site)
        .exists()
    )
    return or_(
        Site.site_url != "",
        Site.provisioned_at.is_not(None),
        Site.activated_at.is_not(None),
        *(
            select(1).where(row.site_id == Site.site_id).correlate(Site).exists()
            for row in (SiteApiKey, SiteAccountBinding, PrincipalSiteBinding)
        ),
        ~storage,
    )


class CommercialSiteQueries:
    """Read-only site queries shared by commercial repository consumers."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_site(self, site_id: str) -> Site | None:
        return self.session.get(Site, site_id)

    def knowledge_storage_ids(self, account_id: str) -> list[str]:
        """Physical usage still includes internal projections, not just member seats."""
        statement = select(Site.site_id).where(
            Site.account_id == account_id, Site.status != SITE_STATUS_ARCHIVED
        )
        return list(self.session.scalars(statement))

    def list_sites(
        self,
        *,
        status: str | None = None,
        account_id: str | None = None,
        account_ids: list[str] | None = None,
        site_ids: list[str] | None = None,
        limit: int | None = None,
    ) -> list[Site]:
        statement = select(Site).where(commercial_site())
        if status:
            statement = statement.where(Site.status == status)
        if account_id:
            statement = statement.where(Site.account_id == account_id)
        if account_ids is not None:
            if not account_ids:
                return []
            statement = statement.where(Site.account_id.in_(account_ids))
        if site_ids is not None:
            if not site_ids:
                return []
            statement = statement.where(Site.site_id.in_(site_ids))
        statement = statement.order_by(Site.created_at.desc(), Site.site_id.asc())
        if limit is not None and limit > 0:
            statement = statement.limit(limit)
        return list(self.session.scalars(statement))

    def count_sites(self, *, status: str | None = None) -> int:
        statement = select(func.count(Site.site_id)).where(commercial_site())
        if status:
            statement = statement.where(Site.status == status)
        return int(self.session.scalar(statement) or 0)

    def count_sites_by_account(
        self,
        *,
        account_ids: list[str] | None = None,
        status: str | None = None,
        statuses: list[str] | None = None,
    ) -> dict[str, int]:
        statement = (
            select(Site.account_id, func.count(Site.site_id))
            .where(commercial_site())
            .group_by(Site.account_id)
        )
        if account_ids is not None:
            if not account_ids:
                return {}
            statement = statement.where(Site.account_id.in_(account_ids))
        if status:
            statement = statement.where(Site.status == status)
        if statuses is not None:
            normalized_statuses = [str(item).strip() for item in statuses if str(item).strip()]
            if not normalized_statuses:
                return {}
            statement = statement.where(Site.status.in_(normalized_statuses))
        return {
            str(account_id or ""): int(count or 0)
            for account_id, count in self.session.execute(statement)
            if account_id
        }
