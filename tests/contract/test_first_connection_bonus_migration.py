from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.core.models import Account, FirstConnectionBonus
from tests.contract.test_provider_budget_units_migration import _migrate
from tests.domain.test_provider_budget_postgres import disposable_pg_schema as disposable_pg_schema


@pytest.fixture(params=["sqlite", "postgresql"])
def bonus_engine(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[sa.Engine]:
    sqlite = request.param == "sqlite"
    url = (
        f"sqlite:///{tmp_path / 'bonus.db'}"
        if sqlite
        else request.getfixturevalue("disposable_pg_schema")
    )
    engine = sa.create_engine(url, hide_parameters=True)
    try:
        if sqlite:
            Account.__table__.create(engine)
        _migrate(engine, "stamp" if sqlite else "upgrade", "20261216_0095")
        yield engine
    finally:
        engine.dispose()


def test_first_connection_bonus_round_trip(bonus_engine: sa.Engine) -> None:
    engine = bonus_engine
    _migrate(engine, "upgrade", "20261220_0096")
    _migrate(engine, "downgrade", "20261216_0095")
    assert not sa.inspect(engine).has_table("first_connection_bonuses")
    _migrate(engine, "upgrade", "20261220_0096")
    with engine.begin() as conn:
        conn.execute(sa.insert(Account).values(account_id="a", name="test"))
        conn.execute(
            sa.insert(FirstConnectionBonus).values(
                account_id="a",
                site_id="site",
                remaining=0,
                expires_at=datetime.now(UTC),
            )
        )
    with pytest.raises(RuntimeError, match="reward history"):
        _migrate(engine, "downgrade", "20261216_0095")
    with engine.connect() as conn:
        assert conn.scalar(sa.select(FirstConnectionBonus.account_id)) == "a"
