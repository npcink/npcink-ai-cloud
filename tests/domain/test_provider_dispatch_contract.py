"""Contract: every hosted provider dispatch passes the budget choke point.

ADR-055 requires every provider dispatch to claim the account-level spend
budget before the adapter call. This module enforces that contract with two
layers:

1. a real image prompt reservation, dispatch and settlement on success or timeout;
2. a structural scan that fails when a new adapter ``execute`` call site
   appears outside the reviewed, claimed files, so a new dispatch path cannot
   silently bypass the choke point.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import select

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderExecutionResult,
)
from app.adapters.providers.compatibility import NormalizedProviderUsage
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import dispose_engine, get_session, init_schema
from app.core.models import ProviderBudgetClaim, ProviderCallRecord, RunRecord, Site
from app.domain.routing.models import RoutingCandidate
from app.domain.runtime.provider_budget import IMAGE_PROMPT_ROUTE, ProviderBudgetService
from app.domain.runtime.provider_execution import RuntimeProviderExecutionService
from tests.domain.test_native_provider_budget import native_request, seed_native_budget
from tests.domain.test_runtime_provider_execution import (
    RecordingUsageRecorder,
    SequenceProvider,
    create_run,
)

CLOUD_ROOT = Path(__file__).resolve().parents[2]

# Files allowed to contain a direct adapter execute call. Every entry is a
# dispatch path that claims the provider account budget before the adapter
# call; the reason names the claiming mechanism reviewed for that file.
CLAIMED_DISPATCH_FILES: dict[str, str] = {
    "app/domain/runtime/provider_execution.py": (
        "candidate chain, image prompt and embedding segment claims"
    ),
    "app/domain/advisor/service.py": "internal advisor summarizer claims before dispatch",
    "app/domain/image_context_evidence/service.py": (
        "image context evidence execution claims before dispatch"
    ),
    "app/domain/model_capabilities/probes.py": (
        "capability probes claim through execute_probe before dispatch"
    ),
    "app/domain/provider_connections/model_tests.py": (
        "exact-model diagnostics commit budget claims before dispatch; "
        "API regression inspects durability"
    ),
    "app/domain/site_knowledge/service.py": (
        "site knowledge embedding dispatch claims before provider execute"
    ),
}

# Adapter-internal delegation is not a dispatch entry point; the upstream
# dispatch path already claimed the budget for that attempt.
ADAPTER_INTERNAL_PREFIXES = ("app/adapters/",)

_EXECUTE_CALL_PATTERN = re.compile(r"(?:provider|adapter)\.execute\(")


def seed_prompt_dispatch(url: str) -> tuple[RoutingCandidate, ProviderExecutionRequest]:
    frozen, request = native_request("prompt-permit", endpoint="responses")
    with get_session(url) as session:
        session.add(Site(site_id="site_alpha", name="Site Alpha", status="active"))
        seed_native_budget(session, daily_cny=1, monthly_cny=1)
        run = create_run(
            RuntimeRepository(session), run_id=request.run_id, execution_kind="image_generation",
            policy={IMAGE_PROMPT_ROUTE: frozen.policy_json},
        )
        session.commit()
        candidate = RoutingCandidate(
            "openai", request.model_id, request.instance_id, request.endpoint_variant,
            "fixture", 100, "healthy",
        )
        return candidate, replace(
            request, site_id=run.site_id, profile_id="text.balanced",
            ability_name="npcink-cloud/image-prompt-translation",
        )


def prompt_result() -> ProviderExecutionResult:
    return ProviderExecutionResult(
        output={"output_text": "translated prompt"}, latency_ms=1, tokens_in=1, tokens_out=1,
        cost=0, reported_usage=NormalizedProviderUsage(1, 1, 1, 0, 0),
    )


@pytest.mark.parametrize("timeout", [False, True])
def test_image_prompt_commits_before_dispatch_and_settles_once(
    tmp_path: Path, timeout: bool,
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'dispatch.db'}"
    init_schema(url)
    candidate, request = seed_prompt_dispatch(url)
    recorder = RecordingUsageRecorder()
    service = RuntimeProviderExecutionService(
        usage_recorder=recorder, budget_guard=ProviderBudgetService(),
    )
    sent = []

    class Provider(SequenceProvider):
        def execute(self, dispatch: ProviderExecutionRequest) -> ProviderExecutionResult:
            sent.append(dispatch.retry_count)
            assert dispatch.skip_legacy_text_cost
            assert not session.in_transaction()
            with get_session(url) as reader:
                claims = list(reader.scalars(select(ProviderBudgetClaim)))
                assert len(claims) == 2 and {c.period_kind for c in claims} == {"day", "month"}
                assert all(c.unit == "CNY" and c.status == "claimed" and c.reserved_cost > 0
                           for c in claims)
                assert reader.scalar(select(ProviderCallRecord)) is None
            if timeout:
                raise ProviderExecutionError("provider.timeout", "synthetic timeout")
            return prompt_result()

    try:
        with get_session(url) as session:
            repository = RuntimeRepository(session)
            run = session.get_one(RunRecord, request.run_id)

            def dispatch() -> ProviderExecutionResult:
                return service.execute_image_prompt(
                    repository=repository, run=run, candidate=candidate,
                    provider=Provider("openai", []), request=request,
                )

            if timeout:
                with pytest.raises(ProviderExecutionError) as failure:
                    dispatch()
                assert failure.value.error_code == "provider.timeout"
            else:
                assert dispatch().output == {"output_text": "translated prompt"}
            session.commit()
            with pytest.raises(ProviderExecutionError) as replay:
                dispatch()
            assert replay.value.error_code == "provider.budget_dispatch_replayed"
            session.commit()
        with get_session(url) as reader:
            expected = None if timeout else 0.00001
            assert sent == [0] and recorder.amounts == [expected]
            call = reader.scalars(select(ProviderCallRecord)).one()
            assert call.error_code == ("provider.timeout" if timeout else None)
            claims = list(reader.scalars(select(ProviderBudgetClaim)))
            assert len(claims) == 2 and all(
                c.status == "reconciled" and c.actual_cost == expected for c in claims
            )
    finally:
        dispose_engine(url)


def test_every_adapter_execute_call_site_is_a_claimed_dispatch_path() -> None:
    unclaimed: list[str] = []
    stale: list[str] = []
    for path in sorted((CLOUD_ROOT / "app").rglob("*.py")):
        relative = path.relative_to(CLOUD_ROOT).as_posix()
        if relative.startswith(ADAPTER_INTERNAL_PREFIXES):
            continue
        text = path.read_text(encoding="utf-8")
        assert ".reserve_legacy(" not in text or relative == (
            "app/domain/runtime/provider_budget.py"
        ), f"{relative}: dispatch must use claim_for_dispatch, not a replayable receipt"
        has_call_site = _EXECUTE_CALL_PATTERN.search(text) is not None
        if has_call_site and relative not in CLAIMED_DISPATCH_FILES:
            unclaimed.append(relative)
        if not has_call_site and relative in CLAIMED_DISPATCH_FILES:
            stale.append(relative)
    assert not unclaimed, (
        "New provider dispatch call sites must claim the provider account budget "
        f"before dispatch (ADR-055) or be reviewed into CLAIMED_DISPATCH_FILES: {unclaimed}"
    )
    assert not stale, f"Claimed dispatch files no longer contain execute call sites: {stale}"
