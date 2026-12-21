from pathlib import Path

from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers


def test_admin_agent_workflow_metadata_projection_is_read_only(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)

    response = client.get(
        "/internal/admin/v1/agent-workflow-metadata",
        headers=build_internal_headers(),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["projection_version"] == "cloud-agent-workflow-metadata.v1"
    assert data["projection_kind"] == "read_only_runtime_metadata"
    assert "compatibility_registry_version" not in data
    assert "registry_version" not in data
    agents = {item["agent_id"]: item for item in data["agents"]}
    assert "internal_ops_advisor_agent" not in agents
    assert agents["site_knowledge_suggestion_agent"]["handoff_owner"] == ("wordpress_local")
    assert agents["site_knowledge_suggestion_agent"]["direct_wordpress_write"] is False
    workflows = {item["workflow_id"]: item for item in data["workflows"]}
    assert workflows["external_web_evidence_preflight"]["handoff_owner"] == ("wordpress_local")
    assert workflows["media_derivative_artifact_generation"]["direct_wordpress_write"] is False

    unauthorized = client.get("/internal/admin/v1/agent-workflow-metadata")
    assert unauthorized.status_code in (401, 403)
