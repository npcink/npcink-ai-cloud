from __future__ import annotations

import pytest
from sqlalchemy import select

from app.adapters.providers.base import ProviderExecutionRequest, ProviderExecutionResult
from app.core.db import get_session, init_schema
from app.core.models import ProviderBudgetClaim, ProviderBudgetCounter, ServiceSetting
from app.domain.model_capabilities.probes import (
    probe_audio_generation,
    probe_embedding,
    probe_text_model,
    probe_vision,
)


class FakeProbeProvider:
    provider_id = "fakeprobe"
    allow_sample_execution: bool
    _http_enabled: bool

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        self.calls += 1
        return ProviderExecutionResult(
            output={"embedding": [0.1, 0.2]},
            latency_ms=1,
            tokens_in=1,
            tokens_out=0,
            cost=0,
        )


def _probe(provider, probe=probe_embedding, endpoint="embeddings", **kwargs):
    return probe(
        provider=provider,
        run_id="capability_probe_budget",
        site_id="admin-capability-probe",
        model_id="probe-test",
        instance_id="fakeprobe-default",
        endpoint_variant=endpoint,
        trace_id="trace-capability-budget",
        **kwargs,
    )


@pytest.mark.parametrize(
    "probe,endpoint",
    [
        (probe_embedding, "embeddings"),
        (probe_vision, "responses"),
        (probe_audio_generation, "t2a_v2"),
    ],
)
@pytest.mark.parametrize("unit", ["usd", "cny"])
def test_limits_alone_cannot_authorize_non_native_probes(tmp_path, probe, endpoint, unit):
    database_url = f"sqlite+pysqlite:///{tmp_path / 'capability-budget.sqlite3'}"
    init_schema(database_url)
    provider = FakeProbeProvider()
    provider.allow_sample_execution = True
    provider._http_enabled = True
    with get_session(database_url) as session:
        session.add(
            ServiceSetting(
                setting_id="provider_account_spend_budget",
                setting_kind="runtime",
                enabled=True,
                status="ready",
                config_json={
                    "providers": {
                        "fakeprobe": {
                            "account_class": "paid",
                            f"daily_{unit}": 1,
                            f"monthly_{unit}": 10,
                        }
                    }
                },
            )
        )
        session.commit()

    result = _probe(
        provider,
        probe,
        endpoint,
        budget_database_url=database_url,
    )
    assert result.state == "verification_failed"
    assert result.error_code == "provider.budget_configuration_missing"
    assert provider.calls == 0
    with get_session(database_url) as session:
        assert session.scalar(select(ProviderBudgetClaim)) is None
        assert session.scalar(select(ProviderBudgetCounter)) is None


@pytest.mark.parametrize(
    "flags",
    [
        {},
        {"allow_sample_execution": True},
        {"_http_enabled": False},
        {"allow_sample_execution": False, "_http_enabled": False},
        {"allow_sample_execution": True, "_http_enabled": True},
    ],
)
@pytest.mark.parametrize(
    "probe,endpoint", [(probe_embedding, "embeddings"), (probe_text_model, "responses")]
)
def test_missing_database_does_not_authorize_dispatch(flags, probe, endpoint):
    provider = FakeProbeProvider()
    vars(provider).update(flags)
    result = _probe(provider, probe, endpoint)
    assert result.error_code == "provider.budget_configuration_missing"
    assert provider.calls == 0


@pytest.mark.parametrize("guarded", [False, True])
def test_explicit_offline_sample_needs_no_claim(guarded: bool) -> None:
    provider = FakeProbeProvider()
    provider.allow_sample_execution = True
    provider._http_enabled = False
    kwargs = {"budget_database_url": "sqlite://"}
    result = _probe(provider, **(kwargs if guarded else {}))
    assert result.state == "verified"
    assert provider.calls == 1
