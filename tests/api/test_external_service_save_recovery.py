from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.core.db import get_session
from app.core.models import ProviderConnection
from app.domain.provider_connections.runtime_settings import (
    apply_provider_connection_runtime_settings,
)
from tests.api.service_routes_test_support import _build_client
from tests.api.web_search_support import seed_search
from tests.conftest import build_internal_headers


def _payload(provider_id: str, **updates: Any) -> dict[str, Any]:
    return {
        "connection_id": f"external_{provider_id}",
        "provider_id": provider_id,
        "provider_type": "web_search_provider",
        "kind": "web_search_provider",
        "display_name": provider_id,
        "enabled": True,
        "base_url": "https://example.test",
        "source_role": "execution_source",
        "capability_ids": ["web_search"],
        "runtime_profile_ids": ["web-search.managed"],
        "metadata": {"ui_source": "external_services", "service_role": "primary"},
        **updates,
    }


@pytest.mark.parametrize(
    "source", ["tavily", "apify", "doubao_search", "bocha", "anysearch", "jina_reader"]
)
def test_retired_search_only_allows_exit(tmp_path: Path, source: str, monkeypatch: Any) -> None:
    db, client = _build_client(tmp_path, providers={})
    path = "/internal/service/admin/provider-connections"
    payload = _payload(source, secretless=source == "jina_reader")
    key = payload["connection_id"]
    def headers(action: str) -> dict[str, str]:
        return build_internal_headers(idempotency_key="retired-" + action)

    for enabled in (False, True):
        response = client.post(
            path, headers=headers(str(enabled)), json={**payload, "enabled": enabled}
        )
        assert response.status_code == 409
    with get_session(db) as session:
        session.add(
            ProviderConnection(
                connection_id=key,
                provider_type="web_search_provider",
                display_name=source,
                config_json={
                    "provider_id": source,
                    "kind": "web_search_provider",
                    "secretless": payload["secretless"],
                },
                secret_ciphertext="synthetic",
                enabled=True,
            )
        )
        session.commit()
    monkeypatch.setattr("app.domain.provider_connections.service.WebSearchService.execute",
                        lambda *_a, **_kw: pytest.fail("retired provider probed"))
    row = client.get(path, headers=build_internal_headers()).json()["data"]["connections"][0]
    assert row["enabled"] and not row["runtime_effective"] and not row["runtime_selection_slot"]
    assert client.post(f"{path}/{key}/test", headers=headers("probe")).status_code == 409
    for action, update, status in [
        ("disable", {"enabled": False}, 200), ("reenable", {"enabled": True}, 409),
        ("replace", {"enabled": False, "credential": "replacement"}, 409),
        ("rename", {"provider_id": "zhihu"}, 409),
        ("clear", {"enabled": False, "credential": ""}, 200),
    ]:
        response = client.patch(
            f"{path}/{key}", headers=headers(action), json={**payload, **update}
        )
        assert response.status_code == status, response.text
    with get_session(db) as session:
        saved = session.get_one(ProviderConnection, key)
        assert not saved.enabled and not saved.secret_ciphertext and saved.last_tested_at is None


@pytest.mark.parametrize("blank", ["   ", "\t\n", "\u3000"])
@pytest.mark.parametrize("field", ["credential", "secret"])
def test_blank_replacement_never_stores_or_disables_the_primary(
    tmp_path: Path, blank: str, field: str,
) -> None:
    _, client = _build_client(tmp_path, providers={})
    path = "/internal/service/admin/provider-connections"
    assert client.post(
        path, headers=build_internal_headers(idempotency_key="primary-create"),
        json=_payload("deepseek_search", credential="  test-primary-key  "),
    ).status_code == 200
    for index, (method, target, payload) in enumerate(
        [
            (client.post, path, _payload("zhihu", **{field: blank})),
            (
                client.patch,
                f"{path}/external_deepseek_search",
                _payload("deepseek_search", **{field: blank}),
            ),
        ]
    ):
        response = method(
            target, headers=build_internal_headers(idempotency_key=f"blank-{index}"), json=payload,
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "provider_connection.credential_blank"
    connections = client.get(path, headers=build_internal_headers()).json()["data"]["connections"]
    assert len(connections) == 1
    assert connections[0]["provider_id"] == "deepseek_search"
    assert connections[0]["enabled"] is True
    settings = client.app.state.services.settings.model_copy(deep=True)
    assert apply_provider_connection_runtime_settings(settings).web_search_count == 0
    assert not hasattr(settings, "web_search_provider")
    assert connections[0]["configured"] is True


def test_absent_null_and_explicit_empty_credential_keep_distinct_meanings(tmp_path: Path) -> None:
    _, client = _build_client(tmp_path, providers={})
    path = "/internal/service/admin/provider-connections"
    payload = _payload("deepseek_search")
    assert client.post(path, headers=build_internal_headers(idempotency_key="keep-create"),
                       json={**payload, "credential": "test-saved-key"}).status_code == 200
    for index, fields in enumerate([{}, {"credential": None}]):
        response = client.patch(f"{path}/external_deepseek_search",
                                headers=build_internal_headers(idempotency_key=f"keep-{index}"),
                                json={**payload, **fields})
        assert response.status_code == 200
        assert response.json()["data"]["configured"] is True
    response = client.patch(f"{path}/external_deepseek_search",
                            headers=build_internal_headers(idempotency_key="clear-key"),
                            json={**payload, "credential": "", "enabled": False})
    assert response.status_code == 200
    assert response.json()["data"]["configured"] is False
    assert response.json()["data"]["enabled"] is False


@pytest.mark.parametrize("mode,expected", [
    ("free", ["deepseek_search"]), ("page_free", ["deepseek_search", "deepseek_fetch"]),
    ("unpriced", []),
])
def test_search_projection_distinguishes_zero_from_missing(
    tmp_path: Path, mode: str, expected: list[str]
) -> None:
    _, client = _build_client(tmp_path, providers={})
    seed_search(client.app.state.services.settings, mode)
    response = client.get(
        "/internal/service/admin/provider-connections", headers=build_internal_headers()
    )
    rows = {r["provider_id"]: r for r in response.json()["data"]["connections"]}
    assert rows["deepseek_search"]["priced_search_sources"] == expected
    assert rows["deepseek_search"]["runtime_effective"] is bool(expected)
    assert rows["zhihu"]["priced_search_sources"] == (
        ["zhihu_search", "zhihu_hot_list"] if expected else []
    )
    assert "synthetic-search-only" not in response.text
