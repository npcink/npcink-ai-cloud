from dataclasses import replace
from json import dumps
from pathlib import Path

import pytest

from app.api.routes.service import _serialize_hosted_runtime_instance
from app.core.db import get_session, init_schema
from app.core.models import CatalogInstance, CatalogModel
from app.domain.catalog.pricing import CNY_TEXT_PRICE_UNIT, TEXT_PRICE_CNY, TEXT_PRICE_FIELDS
from app.domain.catalog.service import CatalogService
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
        rows = [catalog.get_model(model_id), catalog.list_models()["items"][0], admin]
        expected = {"unit": CNY_TEXT_PRICE_UNIT, "status": status, "is_free": is_free,
                    "rates": dict(zip(TEXT_PRICE_FIELDS, rates, strict=True))}
        assert hidden not in dumps(rows)
        assert all(row[TEXT_PRICE_CNY] == expected for row in rows)
        assert all(not {"price_input", "price_output"} & row.keys() for row in rows)
