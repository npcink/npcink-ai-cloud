"""A storage row is not an unclaimed WordPress identity."""

from app.adapters.repositories.commercial_account_site_repository import (
    CommercialAccountSiteRepository,
)
from app.core.models import Site
from app.domain.commercial.errors import (
    CommercialConflictError,
    CommercialNotFoundError,
    CommercialPermissionError,
)


def lock_member_site(repository: CommercialAccountSiteRepository, site_id: str) -> Site | None:
    site = repository.get_site_for_update(site_id)
    if site is not None and not repository.list_sites(site_ids=[site_id]):
        # Never return None for a reserved ID: upsert callers would overwrite it.
        raise CommercialPermissionError("service.site_not_available", "Site unavailable")
    return site


def lock_activation_site(repository: CommercialAccountSiteRepository, site_id: str) -> Site | None:
    # Like provisioning, lock Account before Site. A scalar lookup avoids stale ORM state.
    owner = repository.site_owner_id(site_id)
    if owner and repository.get_account_for_update(owner) is None:
        raise CommercialNotFoundError("service.account_not_found", "Account unavailable")
    site = lock_member_site(repository, site_id)
    if site is not None and site.account_id != owner:
        raise CommercialConflictError("service.site_account_binding_conflict", "Site owner changed")
    return site
