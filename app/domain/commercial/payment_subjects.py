"""Stable customer-facing subjects for external payment providers."""

from __future__ import annotations

PAYMENT_SUBJECT_BRAND = "Npcink AI Cloud"

_SUBSCRIPTION_TIER_NAMES = {
    "free": "Free",
    "plus": "Plus",
    "pro": "Pro",
    "agency": "Agency",
}


def build_credit_payment_subject(*, ai_credits: int) -> str:
    return f"{PAYMENT_SUBJECT_BRAND} 购买 {ai_credits:,} AI 积分"


def build_subscription_payment_subject(*, tier_id: str) -> str:
    """Return the stable Chinese payment descriptor for a monthly plan order."""
    normalized_tier_id = str(tier_id or "").strip().lower()
    tier_name = _SUBSCRIPTION_TIER_NAMES.get(normalized_tier_id, "")
    if tier_name:
        return f"{PAYMENT_SUBJECT_BRAND} {tier_name} 月度套餐"
    return f"{PAYMENT_SUBJECT_BRAND} 月度套餐"
