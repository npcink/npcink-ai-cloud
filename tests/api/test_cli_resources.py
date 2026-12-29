"""Use real CLI arguments, scoped tokens and local catalog fixtures; no live dispatch."""

import json
from pathlib import Path

from sqlalchemy import func, select

from app.api.admin_cli_auth import issue_admin_cli_token
from app.core.db import dispose_engine, get_session
from app.core.models import (
    CatalogCapabilityEvidence,
    ProviderBudgetClaim,
    ProviderCallRecord,
    ProviderConnection,
    RunRecord,
    ServiceAuditEvent,
)
from cli.npcink_cli.app import run
from tests.api.test_cli_runtime_pages import LocalTransport
from tests.api.test_image_source_runtime import _build_client as image_client
from tests.api.test_wordpress_ai_connector_runtime import _build_client
from tests.conftest import build_internal_headers

PATH = "/internal/admin/v1/cli-resources"


def _token(db: str) -> str:
    return str(
        issue_admin_cli_token(
            database_url=db, created_by="fixture", resource_read=True, ttl_seconds=300, max_active=2
        )["token"]
    )


def test_configuration_not_dispatch(tmp_path: Path, capsys):
    db, client, provider = _build_client(tmp_path, price_text=True)
    try:
        token = _token(db)
        transport = LocalTransport(client)
        with get_session(db) as session:
            row = session.get(ProviderConnection, "openai")
            assert row
            row.display_name = "private-name"
            row.last_error_message = "private-message"
            row.metadata_json = {"freeform": "private-data"}
            session.commit()

        def read(dataset):
            assert (
                run(
                    ["resources", dataset, "--format", "contract"],
                    environ={"NPCINK_CLOUD_TOKEN": token},
                    transport=transport,
                )
                == 0
            )
            raw = capsys.readouterr().out
            assert not any(
                value in raw
                for value in (
                    "private-",
                    "configured-in-test",
                    "api.openai.test",
                    "site_alpha",
                    "site_id",
                    "last_error_message",
                    "metadata",
                    "latest_run",
                    "operator_note",
                    "route_fingerprint",
                    "secret_ciphertext",
                    "base_url",
                    "repair",
                    "provider_display_name",
                )
            )
            response = json.loads(raw)
            assert response["request"] == {
                "method": "GET",
                "path": PATH,
                "query": {"dataset": dataset},
            }
            data = response["data"]
            assert data["dataset"] == dataset and data["dispatch_guaranteed"] is False
            return data["items"]

        (connection,) = read("providers")
        assert connection["provider_id"] == connection["budget_provider_id"] == "openai"
        instances = {r["instance_id"]: r for r in read("models")}
        text = instances["openai-wp-ai-connector-test"]
        assert text["capability_evidence"]["text"]["state"] == "verified"
        assert text["text_price_cny"]["status"] == "ready"
        assert text["text_price_cny"]["rates"]["price_input"] is not None
        profiles = {r["profile_id"]: r for r in read("profiles")}
        assert profiles["vision.ai"]["source_profile_id"] == "wp-ai.short-text"
        assert transport.calls == 3
        with get_session(db) as session:
            audit = session.scalars(select(ServiceAuditEvent).where(ServiceAuditEvent.path == PATH))
            assert sorted(a.payload_json["dataset"] for a in audit) == [
                "models",
                "profiles",
                "providers",
            ]
            evidence = session.scalar(
                select(CatalogCapabilityEvidence).where(
                    CatalogCapabilityEvidence.instance_id == "openai-wp-ai-image-test",
                    CatalogCapabilityEvidence.capability == "image_generation",
                )
            )
            assert (
                evidence
                and "image_generation" in instances[evidence.instance_id]["capability_evidence"]
            )
            evidence.route_fingerprint = "stale-route"
            session.commit()
        image = next(i for i in read("models") if i["instance_id"] == "openai-wp-ai-image-test")
        assert "image_generation" not in image["capability_evidence"]
        assert not provider.requests
        with get_session(db) as session:
            for model in (ProviderCallRecord, ProviderBudgetClaim, RunRecord):
                assert session.scalar(select(func.count()).select_from(model)) == 0
        headers = {"Authorization": f"Bearer {token}"}
        for query in (
            "",
            "dataset=providers&raw=1",
            "dataset=accounts",
            "dataset=models&dataset=models",
        ):
            assert client.get(f"{PATH}?{query}", headers=headers).status_code == 422
        assert (
            client.get(PATH + "?dataset=models", headers=build_internal_headers()).status_code
            == 403
        )
        assert client.get(PATH + "?dataset=models").status_code in (401, 403)
    finally:
        client.close()
        dispose_engine(db)


def test_explicit_zero_price_not_missing(tmp_path: Path):
    db, client = image_client(
        tmp_path,
        settings_overrides={
            "image_source_pexels_api_key": "placeholder",
            "image_source_provider": "pexels",
            "image_source_unsplash_access_key": None,
        },
    )
    try:
        headers = {"Authorization": "Bearer " + _token(db)}
        response = client.get(PATH + "?dataset=providers", headers=headers)
        assert response.headers["cache-control"] == "no-store"
        (row,) = response.json()["data"]["items"]
        assert row["source_prices"] == [{"source": "pexels", "unit": "CNY/query", "amount": 0}]
        with get_session(db) as session:
            conn = session.get(ProviderConnection, "image_pexels")
            assert conn is not None
            conn.config_json = {k: v for k, v in conn.config_json.items() if k != "query_price_cny"}
            session.commit()
        (row,) = client.get(PATH + "?dataset=providers", headers=headers).json()["data"]["items"]
        assert row["source_prices"][0]["amount"] is None
    finally:
        client.close()
        dispose_engine(db)
