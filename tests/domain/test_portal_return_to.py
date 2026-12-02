from __future__ import annotations

import pytest

from app.domain.portal_sessions.return_target import sanitize_portal_return_to


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("", "/portal"),
        ("/portal", "/portal"),
        ("/portal/account?tab=orders#payment-orders", "/portal/account?tab=orders#payment-orders"),
        ("/portal/account/../usage", "/portal/usage"),
        ("/portal/search/%E8%AE%A2%E5%8D%95", "/portal/search/%E8%AE%A2%E5%8D%95"),
        ("/portal/%2e%2e/admin", "/portal"),
        ("/portal/%252e%252e/admin", "/portal"),
        ("/portal/../admin", "/portal"),
        ("/portal/account%3Ftab=orders", "/portal"),
        ("/portal/account%23orders", "/portal"),
        ("/portal/\taccount", "/portal"),
        ("/portal/account%0A", "/portal"),
        ("/portal/\\account", "/portal"),
        ("//example.test", "/portal"),
        ("https://example.test/portal", "/portal"),
        ("/portal-preview", "/portal"),
        ("/portal/" + ("a" * 300), "/portal"),
    ],
)
def test_portal_return_target_is_canonical_and_local(target: str, expected: str) -> None:
    assert sanitize_portal_return_to(target) == expected
