from dataclasses import replace
from json import dumps
from pathlib import Path

import pytest
from sqlalchemy import event

from app.api.routes.service import _serialize_hosted_runtime_instance
from app.core.db import get_session, init_schema
from app.core.models import CatalogInstance, CatalogModel, RoutingBinding, RoutingProfile
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY, TEXT_PRICE_FIELDS
from app.domain.catalog.service import CatalogService
from app.domain.usage.service import UsageService
from app.domain.wordpress_ai_connector.routing_profiles import (
    ADMIN_PROFILE_REVISION_PREFIX,
    TEXT_MODEL_PROFILE_IDS,
    VISION_AI_PROFILE_ID,
    WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID,
)
from tests.domain.test_native_text_pricing import QUOTE
from tests.domain.test_provider_budget_postgres import disposable_pg, disposable_pg_schema  # noqa: F401
from tests.domain.test_runtime_provider_transactions import provider


@pytest.mark.parametrize("database", ["sqlite", "postgres"])
def test_native_text_quote_is_projected_consistently_without_provenance(
    database: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    if database == "postgres":
        database_url = request.getfixturevalue("disposable_pg")
    else:
        database_url = f"sqlite+pysqlite:///{tmp_path / 'quote-views.sqlite3'}"
        init_schema(database_url)
    adapter = provider()
    snapshot = adapter.fetch_catalog()
    model_seed = snapshot.models[0]
    model_id = model_seed.model_id
    instance_id = model_seed.instances[0].instance_id
    catalog = CatalogService(database_url, providers={adapter.provider_id: adapter})
    usage = UsageService(database_url)
    hidden = "quote-private-source-revision-and-note"
    quote = dict(QUOTE, source=hidden, revision=hidden, note=hidden)
    cases = (
        (quote, "ready", False, (2.0, 8.0, 0.04, None)),
        (dict(quote, price_input=0, price_output=0, price_cache_read=0),
         "ready", True, (0.0, 0.0, 0.0, None)),
        (dict(quote, price_input=0, price_output=0, price_cache_read=0, price_cache_write=5),
         "ready", False, (0.0, 0.0, 0.0, 5.0)),
        (dict(quote, price_output=None), "partial", None, (2.0, None, 0.04, None)),
        (dict(quote, price_input=0.0005), "invalid", None, (None,) * 4),
        (dict(quote, unit="per_million_tokens_usd"), "invalid", None, (None,) * 4),
        (dict(quote, source=""), "invalid", None, (None,) * 4),
        ("damaged", "invalid", None, (None,) * 4),
        (dict(quote, price_input=None, price_output=None, price_cache_read=None),
         "missing", None, (None,) * 4),
        (None, "missing", None, (None,) * 4),
    )
    shared_profile = WP_AI_CONNECTOR_SHORT_TEXT_PROFILE_ID
    with get_session(database_url) as session:
        session.add_all([
            RoutingProfile(profile_id=key, execution_kind="vision" if key == VISION_AI_PROFILE_ID
                           else "text") for key in TEXT_MODEL_PROFILE_IDS
        ])
        session.add_all([
            RoutingProfile(profile_id=key, execution_kind=kind)
            for key, kind in [("fixture.vision", "vision"), ("fixture.text", "text")]
        ])
        session.add_all([
            RoutingBinding(profile_id=key, candidate_instance_ids=values,
                           revision=f"{ADMIN_PROFILE_REVISION_PREFIX}fixture")
            for key, values in [
                (shared_profile, [instance_id, "vanished-id"]), ("fixture.vision", [instance_id]),
                ("fixture.text", [instance_id]),
            ]
        ])
        session.commit()
    catalog.store_provider_snapshot(replace(snapshot, models=[replace(
        model_seed, feature="vision", price_input=0.30, price_output=1.20,
    )]))
    for value, status, is_free, rates in cases:
        with get_session(database_url) as session:
            model = session.get_one(CatalogModel, model_id)
            model.raw_json = {} if value is None else {TEXT_PRICE_CNY: value}
            assert (model.price_input, model.price_output) == (0.30, 1.20)
            session.commit()
            admin = _serialize_hosted_runtime_instance(
                session.get_one(CatalogInstance, instance_id), model,
            )
        profile = usage.get_hosted_profile_metadata(shared_profile)
        rows = [catalog.get_model(model_id), catalog.list_models()["items"][0], admin,
                usage.get_hosted_instance_metadata(instance_id), profile["candidates"][0]]
        expected = {"unit": CNY_TEXT_PRICE_UNIT, "status": status, "is_free": is_free,
                    "rates": dict(zip(TEXT_PRICE_FIELDS, rates, strict=True))}
        assert hidden not in dumps([rows, profile])
        assert all(row[TEXT_PRICE_CNY] == expected for row in rows)
        assert all(not {"price_input", "price_output"} & row.keys() for row in rows)
        assert "pricing" not in profile
        pricing = profile["pricing_cny"]
        assert pricing["unit"] == CNY_TEXT_PRICE_UNIT
        coverage = "partial" if status in {"ready", "partial"} else "unavailable"
        assert pricing["status"] == coverage
        assert pricing["counts"]["missing"] == (2 if status == "missing" else 1)
        assert sum(pricing["counts"].values()) == 2
        for key, rate in zip(TEXT_PRICE_FIELDS, rates, strict=True):
            assert pricing["ranges"][key] == {"min": rate, "max": rate}

    with get_session(database_url) as session:
        model = session.get_one(CatalogModel, model_id)
        model.price_input = model_seed.price_input
        model.price_output = model_seed.price_output
        model.raw_json = {TEXT_PRICE_CNY: quote}
        session.commit()
    for key in TEXT_MODEL_PROFILE_IDS:
        pricing = usage.get_hosted_profile_metadata(key)["pricing_cny"]
        assert pricing["status"] == "partial"
        assert pricing["counts"]["ready"] == 1
    independent = usage.get_hosted_profile_metadata("fixture.vision")
    assert independent["pricing_cny"] is None and "pricing" not in independent
    assert independent["candidates"][0][TEXT_PRICE_CNY] is None
    assert not {"price_input", "price_output"} & independent["candidates"][0].keys()
    assert usage.get_hosted_profile_metadata("fixture.text")["pricing_cny"]["status"] == "complete"

    with get_session(database_url) as session:
        bind = session.get_bind()
    sql: list[str] = []

    def collect(_conn, _cursor, statement, _parameters, _context, _executemany):
        sql.append(statement)

    event.listen(bind, "before_cursor_execute", collect)
    try:
        usage.get_hosted_profile_metadata(shared_profile)
    finally:
        event.remove(bind, "before_cursor_execute", collect)
    assert len(sql) == 4  # profile, binding, batched instances and batched models

    for feature in ("text", "text_generation", "image_generation", "embedding"):
        with get_session(database_url) as session:
            session.get_one(CatalogModel, model_id).feature = feature
            session.commit()
        projected = catalog.get_model(model_id)[TEXT_PRICE_CNY]
        pricing = usage.get_hosted_profile_metadata("fixture.text")["pricing_cny"]
        if feature in {"text", "text_generation"}:
            assert projected["status"] == "ready"
            assert pricing["status"] == "complete"
        else:
            assert projected is None
            assert pricing["status"] == "unavailable"
    with get_session(database_url) as session:
        primary = session.get_one(CatalogModel, model_id)
        primary.feature = model_seed.feature
        session.add(CatalogModel(
            model_id="fixture/another-text", provider_id=primary.provider_id,
            family=primary.family, feature=primary.feature, status=primary.status,
            revision=primary.revision,
            raw_json={TEXT_PRICE_CNY: dict(quote, price_input=0, price_output=None)},
        ))
        session.flush()
        instance = session.get_one(CatalogInstance, instance_id)
        session.add(CatalogInstance(
            instance_id="other-instance", model_id="fixture/another-text",
            provider_id=instance.provider_id, endpoint_variant=instance.endpoint_variant,
            region=instance.region,
        ))
        binding = session.get(RoutingBinding, "fixture.text")
        binding.candidate_instance_ids = [instance_id, "other-instance", instance_id]
        session.commit()
    mixed = usage.get_hosted_profile_metadata("fixture.text")["pricing_cny"]
    assert mixed["status"] == "partial"
    assert mixed["counts"] == {"ready": 1, "partial": 1, "missing": 0, "invalid": 0}
    assert mixed["ranges"]["price_input"] == {"min": 0, "max": 2}
    assert mixed["ranges"]["price_output"] == {"min": 8, "max": 8}

    with get_session(database_url) as session:
        session.get(RoutingBinding, "fixture.text").candidate_instance_ids = []
        session.commit()
    empty = usage.get_hosted_profile_metadata("fixture.text")
    assert empty["pricing_cny"]["status"] == "no_samples"
