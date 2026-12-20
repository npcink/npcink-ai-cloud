from __future__ import annotations

import pytest

from app.domain.commercial.payment_subjects import (
    build_credit_payment_subject,
    build_subscription_payment_subject,
)


def test_credit_payment_subject() -> None:
    assert build_credit_payment_subject(ai_credits=1234) == "Npcink AI Cloud 购买 1,234 AI 积分"


@pytest.mark.parametrize(
    ("tier_id", "expected"),
    [
        ("plus", "Npcink AI Cloud Plus 月度套餐"),
        ("pro", "Npcink AI Cloud Pro 月度套餐"),
        ("agency", "Npcink AI Cloud Agency 月度套餐"),
        ("unknown", "Npcink AI Cloud 月度套餐"),
    ],
)
def test_subscription_payment_subjects_are_stable_chinese_descriptors(
    tier_id: str,
    expected: str,
) -> None:
    subject = build_subscription_payment_subject(tier_id=tier_id)

    assert subject == expected
    assert len(subject) <= 256
