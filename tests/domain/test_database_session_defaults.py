from __future__ import annotations

import pytest
from sqlalchemy.engine import Engine

from app.core import db


def test_postgresql_sessions_share_engine_with_existing_connection_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # SQLAlchemy builds the real engine and pool lazily; no server is contacted.
    database_url = "postgresql+psycopg://db.invalid/cloud_session_test"
    engine_options: list[dict[str, object]] = []
    create_engine = db.create_engine

    def observe_engine(url: str, **options: object) -> Engine:
        engine_options.append(options)
        return create_engine(url, **options)

    monkeypatch.setattr(db, "create_engine", observe_engine)
    try:
        with db.get_session(database_url) as first, db.get_session(database_url) as second:
            assert first.get_bind() is second.get_bind()
        assert len(engine_options) == 1
        options = engine_options[0]
        assert options["pool_size"] == 2
        assert options["max_overflow"] == 1
        assert options["pool_timeout"] == 10
        assert options["pool_recycle"] == 1800
        assert options["connect_args"] == {"connect_timeout": 5}
    finally:
        db.dispose_engine(database_url)
