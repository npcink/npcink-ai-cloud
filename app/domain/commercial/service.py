from __future__ import annotations

from app.domain.commercial.audit_context import ServiceAuditContext
from app.domain.commercial.mixins import (
    CommercialServiceAccountMixin,
    CommercialServiceAdminMixin,
    CommercialServiceAuditMixin,
    CommercialServiceBillingMixin,
    CommercialServicePaymentMixin,
    CommercialServicePortalMixin,
    CommercialServiceRuntimeMixin,
    CommercialServiceSiteMixin,
    CommercialServiceSubscriptionCommerceMixin,
    CommercialServiceSupportMixin,
)
from app.domain.commercial.plan_catalog import (
    CANONICAL_TIER_PLAN_IDS,
    DEFAULT_FREE_PLAN_ID,
    DEFAULT_FREE_PLAN_KIND,
    DEFAULT_FREE_PLAN_SOURCE,
    DEFAULT_FREE_PLAN_VERSION_ID,
    DEFAULT_FREE_SUBSCRIPTION_SOURCE,
    DEFAULT_PLAN_TIER_ID,
    PLAN_TIER_REGISTRY,
)


class CommercialService(
    CommercialServiceSubscriptionCommerceMixin,
    CommercialServiceAccountMixin,
    CommercialServiceSiteMixin,
    CommercialServiceBillingMixin,
    CommercialServicePaymentMixin,
    CommercialServicePortalMixin,
    CommercialServiceSupportMixin,
    CommercialServiceAdminMixin,
    CommercialServiceRuntimeMixin,
    CommercialServiceAuditMixin,
):
    """Commercial service facade composed from domain-specific mixins."""

    pass


__all__ = [
    "CANONICAL_TIER_PLAN_IDS",
    "CommercialService",
    "DEFAULT_FREE_PLAN_ID",
    "DEFAULT_FREE_PLAN_KIND",
    "DEFAULT_FREE_PLAN_SOURCE",
    "DEFAULT_FREE_PLAN_VERSION_ID",
    "DEFAULT_FREE_SUBSCRIPTION_SOURCE",
    "DEFAULT_PLAN_TIER_ID",
    "PLAN_TIER_REGISTRY",
    "ServiceAuditContext",
]
