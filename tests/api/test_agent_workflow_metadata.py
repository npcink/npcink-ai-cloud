from pathlib import Path

from app.domain.agent_workflow_metadata import get_agent_handoff_metadata, get_workflow_metadata
from tests.api.service_routes_test_support import _build_client
from tests.conftest import build_internal_headers


def test_metadata_catalog_is_retired(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path)
    path = "/internal/admin/v1/agent-workflow-metadata"
    assert path not in client.app.openapi()["paths"]
    assert client.get(path, headers=build_internal_headers()).status_code == 404


def test_runtime_metadata_keeps_wordpress_ownership() -> None:
    assert not get_agent_handoff_metadata("internal_ops_advisor_agent")
    for item in (
        get_agent_handoff_metadata("site_knowledge_suggestion_agent"),
        get_workflow_metadata("external_web_evidence_preflight"),
        get_workflow_metadata("media_derivative_artifact_generation"),
    ):
        assert item["handoff_owner"] == "wordpress_local"
        assert item["direct_wordpress_write"] is False
