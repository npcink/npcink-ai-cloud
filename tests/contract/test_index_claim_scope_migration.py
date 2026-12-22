import pytest
import sqlalchemy as sa

from tests.contract.test_provider_budget_units_migration import (
    _migrate,
    _seed,
)
from tests.contract.test_provider_budget_units_migration import (
    parent_database as parent_database,
)
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema


def test_index_attribution_preserves_prior_claims(parent_database):
    engine = parent_database
    _seed(engine)
    _migrate(engine, "upgrade", "20261220_0096")
    _migrate(engine, "upgrade", "20261222_0097")
    _migrate(engine, "downgrade", "20261220_0096")
    _migrate(engine, "upgrade", "20261222_0097")
    with engine.begin() as conn:
        assert (
            conn.scalar(
                sa.text("SELECT count(*) FROM provider_budget_claims WHERE index_site_id IS NULL")
            )
            > 0
        )
        conn.execute(
            sa.text(
                "UPDATE provider_budget_claims SET index_site_id='site' WHERE period_kind='day'"
            )
        )
    with pytest.raises(RuntimeError, match="subsidy history"):
        _migrate(engine, "downgrade", "20261220_0096")
