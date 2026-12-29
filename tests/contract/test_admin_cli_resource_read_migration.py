"""Exercise the actual token table and revision on an isolated SQLite database."""

import sqlalchemy as sa
from alembic.script import ScriptDirectory

from tests.contract.test_provider_budget_units_migration import _config, _migrate


def test_admin_cli_resource_read_is_opt_in_across_migration() -> None:
    engine = sa.create_engine("sqlite://")
    scripts = ScriptDirectory.from_config(_config())
    original = scripts.get_revision("20261211_0093")
    assert original is not None and isinstance(original.down_revision, str)
    _migrate(engine, "stamp", original.down_revision)
    _migrate(engine, "upgrade", original.revision)
    # 0094–0097 do not change admin_api_tokens.
    _migrate(engine, "stamp", "20261222_0097")
    insert = sa.text(
        "INSERT INTO admin_api_tokens "
        "(token_id, token_hash, label, scope, status, created_by, expires_at) "
        "VALUES (:id, :hash, '', 'read_only', 'active', 'admin', '2030-01-01')"
    )
    with engine.begin() as db:
        db.execute(insert, {"id": "old", "hash": "a" * 64})
    _migrate(engine, "upgrade", "20261229_0098")
    table = sa.Table("admin_api_tokens", sa.MetaData(), autoload_with=engine)
    assert not table.c.resource_read.nullable
    with engine.begin() as db:
        db.execute(insert, {"id": "new", "hash": "b" * 64})
        assert db.scalars(sa.select(table.c.resource_read)).all() == [False, False]
        db.execute(table.update().where(table.c.token_id == "new").values(resource_read=True))
    _migrate(engine, "downgrade", "20261222_0097")
    assert (
        "resource_read" not in sa.Table("admin_api_tokens", sa.MetaData(), autoload_with=engine).c
    )
    _migrate(engine, "upgrade", "20261229_0098")
    with engine.connect() as db:
        assert db.execute(
            sa.select(table.c.token_hash, table.c.scope, table.c.resource_read).order_by(
                table.c.token_id
            )
        ).all() == [("b" * 64, "read_only", False), ("a" * 64, "read_only", False)]
