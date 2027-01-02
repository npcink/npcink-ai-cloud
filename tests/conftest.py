from __future__ import annotations

import base64
import os
import socket
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

os.environ.setdefault("NPCINK_CLOUD_ENVIRONMENT", "test")
os.environ["NPCINK_CLOUD_INTERNAL_AUTH_TOKEN"] = "npcink-cloud-internal-test-token-32b"
os.environ["NPCINK_CLOUD_ADMIN_SESSION_SECRET"] = "npcink-cloud-ops-session-secret-32b"
os.environ["NPCINK_CLOUD_PORTAL_JWT_SECRET"] = "npcink-cloud-portal-jwt-secret-32b"
os.environ["NPCINK_CLOUD_SERVICE_SETTINGS_SECRET"] = base64.urlsafe_b64encode(
    b"S" * 32
).decode()
os.environ["NPCINK_CLOUD_SERVICE_SETTINGS_ENCRYPTION_KEY_ID"] = "test-service-settings-key"
os.environ["NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_SECRET"] = base64.urlsafe_b64encode(
    b"R" * 32
).decode()
os.environ["NPCINK_CLOUD_RUNTIME_DATA_ENCRYPTION_KEY_ID"] = "test-runtime-data-key"
for _provider_env_name in (
    "NPCINK_CLOUD_OPENAI_API_KEY",
    "NPCINK_CLOUD_ANTHROPIC_API_KEY",
    "NPCINK_CLOUD_LITELLM_API_KEY",
    "NPCINK_CLOUD_VLLM_API_KEY",
    "NPCINK_CLOUD_TEI_API_KEY",
    "NPCINK_CLOUD_OPENROUTER_API_KEY",
    "NPCINK_CLOUD_SILICONFLOW_API_KEY",
):
    os.environ[_provider_env_name] = ""
for _provider_flag_name in (
    "NPCINK_CLOUD_TEI_PROVIDER_ENABLED",
    "NPCINK_CLOUD_SILICONFLOW_PROVIDER_ENABLED",
):
    os.environ[_provider_flag_name] = "false"
os.environ["NPCINK_CLOUD_OPENAI_SAMPLE_CATALOG_PROFILE"] = ""
os.environ["NPCINK_CLOUD_SITE_KNOWLEDGE_EMBEDDING_PROVIDER"] = "deterministic"
os.environ.pop("NPCINK_CLOUD_SITE_KNOWLEDGE_VECTOR_BACKEND", None)
os.environ["NPCINK_CLOUD_OTEL_EXPORTER_OTLP_ENDPOINT"] = ""

from app.adapters.providers.base import ProviderAdapter
from app.adapters.providers.openai import OpenAIProviderAdapter
from app.adapters.providers.route_identity import provider_connection_route
from app.adapters.repositories.catalog_repository import (
    CatalogRepository,
    provider_route_identities,
)
from app.api.auth import build_portal_session_token
from app.core.config import Settings
from app.core.db import get_session
from app.core.models import (
    SITE_API_KEY_STATUS_ACTIVE,
    SITE_STATUS_ACTIVE,
    SUBSCRIPTION_STATUS_ACTIVE,
    AccountEntitlementSnapshot,
    AccountSubscription,
    CatalogCapabilityEvidence,
    CatalogInstance,
    CatalogModel,
    Plan,
    PlanVersion,
    ProviderConnection,
    ServiceSetting,
    Site,
    SiteApiKey,
)
from app.core.secrets import encrypt_site_api_signing_secret
from app.core.security import (
    build_body_digest,
    build_canonical_request,
    build_hmac_signature,
    build_secret_hash,
)
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY
from app.domain.commercial.service import CommercialService
from app.domain.model_capabilities.evidence import (
    capability_route_fingerprint,
    text_dispatch_fingerprint,
)
from app.domain.runtime.provider_budget import SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET

TEST_SECRET = "npcink-cloud-test-secret-for-hmac-sha256-32b"
TEST_KEY_ID = "key_default"
TEST_INTERNAL_AUTH_TOKEN = "npcink-cloud-internal-test-token-32b"
TEST_ADMIN_SESSION_SECRET = "npcink-cloud-ops-session-secret-32b"
TEST_PORTAL_JWT_SECRET = "npcink-cloud-portal-jwt-secret-32b"


@pytest.fixture
def allow_example_callback_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    original_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(
        host: object,
        port: object,
        *args: object,
        **kwargs: object,
    ) -> list[tuple[int, int, int, str, tuple[str, object]]]:
        if str(host).lower().rstrip(".") == "example.com":
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    "",
                    ("93.184.216.34", port or 443),
                )
            ]
        return original_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


def seed_site_auth(
    database_url: str,
    *,
    site_id: str,
    key_id: str = TEST_KEY_ID,
    secret: str = TEST_SECRET,
    scopes: list[str] | None = None,
    site_status: str = SITE_STATUS_ACTIVE,
    key_status: str = SITE_API_KEY_STATUS_ACTIVE,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
    subscription_status: str = SUBSCRIPTION_STATUS_ACTIVE,
    entitlements: dict[str, object] | None = None,
    budgets: dict[str, object] | None = None,
    concurrency: dict[str, object] | None = None,
    policy: dict[str, object] | None = None,
    site_metadata: dict[str, object] | None = None,
) -> None:
    CommercialService(
        database_url,
        settings=Settings(
            _env_file=None,
            environment="test",
            database_url=database_url,
            redis_url="redis://localhost:6379/0",
            internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
            admin_session_secret=TEST_ADMIN_SESSION_SECRET,
            portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
        ),
    ).provision_runtime_baseline(
        site_id=site_id,
        key_id=key_id,
        secret=secret,
        site_name=site_id,
        scopes=scopes or [],
    )
    with get_session(database_url) as session:
        site = session.get(Site, site_id)
        assert site is not None
        site.name = site.name or site_id
        site.status = site_status
        if site_metadata is not None:
            site.metadata_json = site_metadata

        api_key = session.get(SiteApiKey, key_id)
        assert api_key is not None
        api_key.site_id = site_id
        api_key.secret_hash = build_secret_hash(secret)
        api_key.signing_secret_ciphertext = encrypt_site_api_signing_secret(
            secret,
            settings=Settings(
                _env_file=None,
                environment="test",
                database_url=database_url,
                redis_url="redis://localhost:6379/0",
                internal_auth_token=TEST_INTERNAL_AUTH_TOKEN,
                admin_session_secret=TEST_ADMIN_SESSION_SECRET,
                portal_jwt_secret=TEST_PORTAL_JWT_SECRET,
            ),
        )
        api_key.scopes_json = scopes or []
        api_key.status = key_status
        api_key.expires_at = expires_at
        api_key.revoked_at = revoked_at

        subscription = session.scalar(
            select(AccountSubscription)
            .where(AccountSubscription.account_id == site.account_id)
            .order_by(AccountSubscription.created_at.desc())
        )
        if subscription is not None:
            subscription.status = subscription_status
            plan_version = session.get(PlanVersion, subscription.plan_version_id)
            has_custom_commercial_policy = any(
                item is not None for item in (entitlements, budgets, concurrency, policy)
            )
            if plan_version is not None and has_custom_commercial_policy:
                custom_plan_id = f"{subscription.plan_id}_{site_id}"[:191]
                custom_plan = session.get(Plan, custom_plan_id)
                if custom_plan is None:
                    custom_plan = Plan(
                        plan_id=custom_plan_id,
                        name=custom_plan_id,
                        status="published",
                        description=None,
                        metadata_json={"source": "seed_site_auth"},
                    )
                    session.add(custom_plan)
                    session.flush()
                subscription.plan_id = custom_plan_id
                custom_plan_version_id = f"{subscription.plan_version_id}_{site_id}"[:191]
                custom_version_label = f"test_{site_id}"[:64]
                custom_plan_version = session.get(PlanVersion, custom_plan_version_id)
                if custom_plan_version is None:
                    custom_plan_version = PlanVersion(
                        plan_version_id=custom_plan_version_id,
                        plan_id=custom_plan_id,
                        version_label=custom_version_label,
                        status=plan_version.status,
                        currency=plan_version.currency,
                        entitlements_json=dict(plan_version.entitlements_json or {}),
                        budgets_json=dict(plan_version.budgets_json or {}),
                        concurrency_json=dict(plan_version.concurrency_json or {}),
                        policy_json=dict(plan_version.policy_json or {}),
                        metadata_json=dict(plan_version.metadata_json or {}),
                    )
                    session.add(custom_plan_version)
                    session.flush()
                subscription.plan_version_id = custom_plan_version_id
                plan_version = custom_plan_version
            if plan_version is not None:
                if entitlements is not None:
                    plan_version.entitlements_json = entitlements
                if budgets is not None:
                    plan_version.budgets_json = budgets
                if concurrency is not None:
                    plan_version.concurrency_json = concurrency
                if policy is not None:
                    plan_version.policy_json = policy

        snapshot = session.scalar(
            select(AccountEntitlementSnapshot)
            .where(AccountEntitlementSnapshot.account_id == site.account_id)
            .order_by(
                AccountEntitlementSnapshot.generated_at.desc(),
                AccountEntitlementSnapshot.id.desc(),
            )
        )
        if snapshot is not None:
            if subscription is not None:
                snapshot.plan_version_id = subscription.plan_version_id
            if entitlements is not None:
                snapshot.entitlements_json = entitlements
            if budgets is not None:
                snapshot.budgets_json = budgets
            if concurrency is not None:
                snapshot.concurrency_json = concurrency
            if policy is not None:
                snapshot.policy_json = policy

        session.commit()


def bind_fixture_provider_route(
    database_url: str, adapter: Any, *, connection_id: str = "openai",
) -> None:
    """Bind an explicitly chosen offline adapter to this fixture's saved connection."""
    with get_session(database_url) as session:
        row = session.get_one(ProviderConnection, connection_id)
        adapter.base_url = row.base_url
        adapter.connection_route = provider_connection_route(row)


def bind_priced_text_fixture(database_url: str, adapter: Any) -> None:
    """Give each sample slot its own model so one frozen quote cannot authorize another slot."""
    with get_session(database_url) as session:
        row = session.get_one(ProviderConnection, "openai")
        if session.get(ServiceSetting, SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET) is None:
            models = list(row.config_json["model_ids"])
            instances = list(session.scalars(select(CatalogInstance).join(CatalogModel).where(
                CatalogInstance.provider_id == "openai", CatalogModel.feature == "text",
                CatalogModel.model_id.in_(models),
            )))
            for instance in instances:
                if instance.model_id != "gpt-4.1-mini" or instance.instance_id.endswith(
                    "-balanced"
                ):
                    continue
                instance.model_id = f"fixture-{instance.instance_id}"
                models.append(instance.model_id)
                session.add(CatalogModel(model_id=instance.model_id, provider_id="openai",
                    family="gpt-4.1", feature="text", status="available", revision="fixture"))
            row.config_json = {**row.config_json, "model_ids": models}
            session.flush()
            seed_text_pricing(session, [instance.instance_id for instance in instances])
            session.commit()
    bind_fixture_provider_route(database_url, adapter)
    seed_verified_text_model_evidence(database_url)


def priced_sample_provider(database_url: str) -> dict[str, ProviderAdapter]:
    """Use a saved, explicitly qualified offline route for runtime integration tests."""
    seed_openai_model_allowlist(database_url)
    return {"openai": bound_openai_fixture(database_url)}


def bound_openai_fixture(
    database_url: str, adapter: ProviderAdapter | None = None,
) -> ProviderAdapter:
    """Use offline execution under the same saved identity as these contract fixtures."""
    chosen = OpenAIProviderAdapter(api_key=None) if adapter is None else adapter
    bind_priced_text_fixture(database_url, chosen)
    return chosen


def seed_text_pricing(
    session: Session, instance_ids: Sequence[str], *,
    daily_cny: float = 10, input_rate: float = 2, output_rate: float = 8,
) -> None:
    """Store synthetic CNY rates on exact configured fixture routes, not on model aliases."""
    routes = provider_route_identities(
        CatalogRepository(session).list_enabled_provider_connections()
    )
    providers = {}
    for instance_id in instance_ids:
        instance = session.get_one(CatalogInstance, instance_id)
        model = session.get_one(CatalogModel, instance.model_id)
        model.raw_json = {**(model.raw_json or {}), TEXT_PRICE_CNY: {
            "unit": CNY_TEXT_PRICE_UNIT, "source": "operator_text_price_cny",
            "revision": model.revision,
            "price_input": input_rate, "price_output": output_rate,
            "route_fingerprint": text_dispatch_fingerprint(instance, routes[instance.provider_id]),
        }}
        providers[instance.provider_id] = {"daily_cny": daily_cny, "monthly_cny": 10}
    session.add(ServiceSetting(
        setting_id=SERVICE_SETTING_PROVIDER_ACCOUNT_SPEND_BUDGET, setting_kind="runtime",
        enabled=True, status="ready", config_json={"providers": providers},
    ))


def seed_openai_model_allowlist(
    database_url: str,
    *,
    model_ids: list[str] | None = None,
    connection_id: str = "openai",
) -> None:
    seed_provider_model_allowlist(
        database_url,
        provider_id="openai",
        kind="openai_compatible",
        model_ids=model_ids or ["gpt-4.1-mini"],
        connection_id=connection_id,
        display_name="OpenAI",
        capability_ids=["text_generation"],
        runtime_profile_ids=["cloud.text-runtime"],
        base_url="https://api.openai.test/v1",
    )


def seed_provider_model_allowlist(
    database_url: str,
    *,
    provider_id: str,
    kind: str,
    model_ids: list[str],
    connection_id: str | None = None,
    display_name: str | None = None,
    capability_ids: list[str] | None = None,
    runtime_profile_ids: list[str] | None = None,
    base_url: str = "https://api.provider.test",
) -> None:
    effective_connection_id = connection_id or provider_id
    with get_session(database_url) as session:
        row = session.get(ProviderConnection, effective_connection_id)
        config_json = {
            "provider_id": provider_id,
            "kind": kind,
            "capability_ids": capability_ids or [],
            "runtime_profile_ids": runtime_profile_ids or [],
            "model_ids": model_ids,
        }
        if row is None:
            row = ProviderConnection(
                connection_id=effective_connection_id,
                provider_type=kind,
                display_name=display_name or provider_id,
                enabled=True,
                base_url=base_url,
                config_json=config_json,
                secret_ciphertext="configured-in-test",
                status="ready",
                source_role="execution_source",
                metadata_json={},
            )
            session.add(row)
        else:
            row.provider_type = kind
            row.display_name = row.display_name or display_name or provider_id
            row.enabled = True
            row.base_url = row.base_url or base_url
            row.config_json = config_json
            row.secret_ciphertext = row.secret_ciphertext or "configured-in-test"
            row.status = "ready"
            row.source_role = row.source_role or "execution_source"
            row.metadata_json = row.metadata_json or {}
        session.commit()


def seed_verified_capability_evidence_for_catalog(database_url: str) -> None:
    """Seed current route evidence for tests exercising runtime execution."""
    seed_verified_text_model_evidence(database_url)
    checked_at = datetime.now(UTC)
    with get_session(database_url) as session:
        routes = provider_route_identities(
            CatalogRepository(session).list_enabled_provider_connections()
        )
        for instance in session.query(CatalogInstance).all():
            for capability in ("vision", "embedding", "image_generation"):
                route_fingerprint = capability_route_fingerprint(
                    capability=capability, instance=instance, route_identities=routes,
                )
                if capability == "vision" and route_fingerprint is None:
                    continue  # No eligible connection; do not invent a vision proof.
                assert route_fingerprint is not None
                evidence = session.scalar(
                    select(CatalogCapabilityEvidence).where(
                        CatalogCapabilityEvidence.instance_id == instance.instance_id,
                        CatalogCapabilityEvidence.capability == capability,
                        CatalogCapabilityEvidence.route_fingerprint == route_fingerprint,
                    )
                )
                if evidence is None:
                    evidence = CatalogCapabilityEvidence(
                        instance_id=instance.instance_id,
                        capability=capability,
                        state="verified",
                        route_fingerprint=route_fingerprint,
                        source="test_fixture",
                        revision="test-fixture",
                        checked_at=checked_at,
                    )
                    session.add(evidence)
                else:
                    evidence.state = "verified"
                    evidence.checked_at = checked_at
        session.commit()


def build_traceparent(trace_id: str) -> str:
    normalized = trace_id.lower().replace("-", "")
    if len(normalized) != 32:
        normalized = normalized.ljust(32, "0")[:32]
    return f"00-{normalized}-0000000000000000-01"


def build_auth_headers(
    method: str,
    path: str,
    *,
    site_id: str,
    key_id: str = TEST_KEY_ID,
    secret: str = TEST_SECRET,
    body: bytes | None = None,
    idempotency_key: str = "",
    nonce: str = "",
    trace_id: str = "0123456789abcdef0123456789abcdef",
    timestamp: str | None = None,
    query: str = "",
) -> dict[str, str]:
    resolved_timestamp = timestamp or str(int(datetime.now(UTC).timestamp()))
    resolved_nonce = nonce or (f"nonce-{trace_id[:24]}" if method.upper() == "POST" else "")
    traceparent = build_traceparent(trace_id)
    payload = body or b""
    canonical_request = build_canonical_request(
        method=method,
        path=path,
        query=query,
        site_id=site_id,
        key_id=key_id,
        timestamp=resolved_timestamp,
        nonce=resolved_nonce,
        idempotency_key=idempotency_key,
        traceparent=traceparent,
        body_digest=build_body_digest(payload),
    )
    signature = build_hmac_signature(secret, canonical_request)

    headers = {
        "X-Npcink-Site-Id": site_id,
        "X-Npcink-Key-Id": key_id,
        "X-Npcink-Timestamp": resolved_timestamp,
        "X-Npcink-Signature": signature,
        "traceparent": traceparent,
    }
    if resolved_nonce:
        headers["X-Npcink-Nonce"] = resolved_nonce
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def merge_json_headers(
    auth_headers: dict[str, str],
    *,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    headers: dict[str, str] = {
        "content-type": "application/json",
        **auth_headers,
    }
    if extra_headers:
        headers.update(extra_headers)
    return headers


def build_internal_headers(
    *,
    internal_token: str = TEST_INTERNAL_AUTH_TOKEN,
    idempotency_key: str = "",
    trace_id: str = "fedcba9876543210fedcba9876543210",
) -> dict[str, str]:
    headers = {
        "X-Npcink-Internal-Token": internal_token,
        "traceparent": build_traceparent(trace_id),
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def build_portal_headers(
    *,
    database_url: str | None = None,
    principal_id: str = "principal:portal-admin@example.com",
    session_version: int = 1,
    secret: str = TEST_PORTAL_JWT_SECRET,
    issuer: str | None = None,
    audience: str | None = None,
    site_id: str = "",
    expires_at: datetime | None = None,
    idempotency_key: str = "",
    trace_id: str = "00112233445566778899aabbccddeeff",
) -> dict[str, str]:
    headers = build_portal_bearer_headers(
        database_url=database_url,
        principal_id=principal_id,
        session_version=session_version,
        secret=secret,
        issuer=issuer,
        audience=audience,
        site_id=site_id,
        expires_at=expires_at,
        idempotency_key=idempotency_key,
        trace_id=trace_id,
    )
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def build_portal_bearer_headers(
    *,
    database_url: str | None = None,
    principal_id: str = "principal:portal-admin@example.com",
    session_version: int = 1,
    secret: str = TEST_PORTAL_JWT_SECRET,
    issuer: str | None = None,
    audience: str | None = None,
    site_id: str = "",
    expires_at: datetime | None = None,
    idempotency_key: str = "",
    trace_id: str = "00112233445566778899aabbccddeeff",
) -> dict[str, str]:
    settings = Settings(
        _env_file=None,
        environment="test",
        portal_jwt_secret=secret,
        portal_jwt_issuer=issuer,
        portal_jwt_audience=audience,
    )
    from uuid import uuid4

    from app.core.models import PortalSession

    sid = uuid4().hex
    issued_at = datetime.now(UTC).replace(microsecond=0)
    expiry = (
        expires_at or issued_at + timedelta(seconds=settings.portal_session_ttl_seconds)
    ).replace(microsecond=0)
    if database_url is not None:
        with get_session(database_url) as session:
            session.add(
                PortalSession(
                    session_id=sid,
                    principal_id=principal_id,
                    session_version=session_version,
                    created_at=min(issued_at, expiry - timedelta(minutes=1)),
                    absolute_expires_at=expiry,
                    auth_method="email_code",
                )
            )
            session.commit()
    token = build_portal_session_token(
        settings,
        session_id=sid,
        principal_id=principal_id,
        session_version=session_version,
        site_id=site_id,
        expires_at=(expiry if expiry > issued_at else None),
        issued_at=issued_at,
    )
    if expires_at is not None and expires_at <= datetime.now(UTC):
        payload = jwt.decode(token, options={"verify_signature": False})
        payload["iat"] = int((expires_at - timedelta(minutes=1)).timestamp())
        payload["exp"] = int(expires_at.timestamp())
        token = jwt.encode(payload, secret, algorithm="HS256")
    headers = {
        "Authorization": f"Bearer {token}",
        "traceparent": build_traceparent(trace_id),
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def seed_verified_text_model_evidence(database_url: str, *, capability: str = "text") -> None:
    """Explicit fake single-capability evidence for tests not exercising qualification itself."""
    with get_session(database_url) as session:
        repository = CatalogRepository(session)
        identities = provider_route_identities(repository.list_enabled_provider_connections())
        for instance in session.query(CatalogInstance).all():
            fingerprint = capability_route_fingerprint(
                capability=capability, instance=instance, route_identities=identities,
            )
            if not fingerprint or not {"text", "vision"}.intersection(instance.capability_tags):
                continue
            repository.upsert_capability_evidence(
                instance_id=instance.instance_id,
                capability=capability,
                state="verified",
                route_fingerprint=fingerprint,
                source="test_fixture",
                revision="test-fixture",
                checked_at=datetime.now(UTC),
                error_code=None,
            )
        session.commit()


@pytest.fixture
def historical_vector_hits(monkeypatch):
    """Opt in only for historical fixtures. Never replace a scoped or live backend."""
    from app.domain.site_knowledge.service import SiteKnowledgeService
    from tests.knowledge_fixtures import HistoricalVectorHits

    original = SiteKnowledgeService._search_backend

    def resolve(service):
        if (service.settings.environment == "test"
                and service.settings.site_knowledge_vector_backend == "postgres_json"
                and service.vector_backend is None):
            return HistoricalVectorHits(service.repository.session)
        return original(service)

    monkeypatch.setattr(SiteKnowledgeService, "_search_backend", resolve)
