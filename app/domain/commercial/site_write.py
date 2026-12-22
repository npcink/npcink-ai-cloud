"""A storage row is not an unclaimed WordPress identity."""

from app.adapters.repositories.commercial_account_site_repository import (
    CommercialAccountSiteRepository,
)
from app.core.models import Site
from app.domain.commercial.errors import CommercialPermissionError


def lock_member_site(repository: CommercialAccountSiteRepository, site_id: str) -> Site | None:
    site = repository.get_site_for_update(site_id)
    if site is not None and not repository.list_sites(site_ids=[site_id]):
        # Never return None for a reserved ID: upsert callers would overwrite it.
        raise CommercialPermissionError("service.site_not_available", "Site unavailable")
    return site
