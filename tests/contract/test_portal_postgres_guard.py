import pytest


def test_production_environment_is_rejected(monkeypatch):
    from tests.integration.test_portal_postgres_acceptance import m4_database_url

    monkeypatch.setenv("NPCINK_TEST_PORTAL_POSTGRES_URL", "postgresql://postgres/fixture")
    monkeypatch.setenv("NPCINK_TEST_PORTAL_ENVIRONMENT", "production")
    with pytest.raises(AssertionError, match="production acceptance is forbidden"):
        m4_database_url.__wrapped__()
