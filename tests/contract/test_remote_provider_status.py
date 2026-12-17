"""Exercise only the embedded read-only Python, never the deployment shell."""

import base64
import json
import os
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import CatalogInstance, CatalogModel, CatalogProvider, ProviderConnection
from app.core.secrets import encrypt_provider_connection_secret

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/remote-provider-status.sh"


@pytest.mark.parametrize(
    "case", ["empty", "deepseek", "siliconflow", "custom", "multiple", "sample"]
)
def test_status_projects_actual_connections_and_registration(tmp_path, monkeypatch, capsys, case):
    url = f"sqlite+pysqlite:///{tmp_path / 'fixture.sqlite3'}"
    init_schema(url)
    for name in list(os.environ):
        if name.startswith("NPCINK_CLOUD_"):
            monkeypatch.delenv(name)
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=url,
        service_settings_secret=base64.urlsafe_b64encode(b"s" * 32).decode(),
        service_settings_encryption_key_id="fixture",
    )
    if case != "sample":
        settings.environment = "fixture"  # no development-only OpenAI sample adapter
    private = "not-for-diagnostic-output"
    provider = "team-alpha" if case in ("custom", "multiple") else case
    kind = "siliconflow" if case == "siliconflow" else "openai_compatible"
    with get_session(url) as session:
        for pid in ("catalog-only", provider):
            session.add(CatalogProvider(provider_id=pid, display_name=private, adapter_type=kind))
        if case == "deepseek":
            session.flush()
            session.add(
                CatalogModel(
                    model_id=private,
                    provider_id=provider,
                    family="text",
                    feature="text",
                    status="active",
                    revision="test",
                )
            )
            session.flush()
            session.add(
                CatalogInstance(
                    instance_id="instance",
                    model_id=private,
                    provider_id=provider,
                    endpoint_variant="responses",
                    region="test",
                )
            )
        if case not in ("empty", "sample"):
            rows = [("active", provider, True, True)]
            if case == "multiple":
                rows += [
                    ("disabled", provider, False, True),
                    ("off", "inactive", False, True),
                    ("missing", "not-ready", True, False),
                ]
            for cid, pid, enabled, configured in rows:
                session.add(
                    ProviderConnection(
                        connection_id=cid,
                        provider_type=kind,
                        display_name=private,
                        enabled=enabled,
                        base_url={"deepseek": "https://api.deepseek.com/v1",
                                  "siliconflow": "https://api.siliconflow.cn/v1"}.get(
                            pid, f"https://example.invalid/{private}?key={private}"
                        ),
                        config_json={"provider_id": pid, "kind": kind, "model_ids": [private]},
                        secret_ciphertext=encrypt_provider_connection_secret(
                            private, settings=settings
                        )
                        if configured
                        else None,
                    )
                )
        session.commit()
    monkeypatch.setattr("app.core.config.Settings", lambda: settings)
    body = SCRIPT.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    exec(compile(body, str(SCRIPT), "exec"), {})
    captured = capsys.readouterr()
    assert private not in captured.out + captured.err
    assert "https://" not in captured.out and "timeout_seconds" not in captured.out
    data = json.loads(captured.out)
    summary = {item["provider_id"]: item for item in data["providers"]}
    connections = {item["connection_id"]: item for item in data["provider_connections"]}
    if case in ("empty", "sample"):
        assert not connections
        assert list(summary) == ([] if case == "empty" else ["openai"])
        if case == "sample":
            assert summary["openai"]["registered"] and not summary["openai"]["configured"]
        return
    assert summary[provider]["registered"] is (case in ("deepseek", "siliconflow"))
    assert summary[provider]["configured"]
    catalog = summary[provider]["catalog"]
    assert (
        catalog["catalog_models_total"]
        == catalog["catalog_instances_total"]
        == int(case == "deepseek")
    )
    assert connections["active"]["enabled"]
    if case == "multiple":
        assert set(summary) == {provider, "inactive", "not-ready"}
        assert set(connections) == {"active", "disabled", "off", "missing"}
        assert connections["off"]["configured"] and not connections["disabled"]["enabled"]
        for pid in ("inactive", "not-ready"):
            assert not summary[pid]["registered"] and not summary[pid]["configured"]
    else:
        assert list(summary) == [provider]
