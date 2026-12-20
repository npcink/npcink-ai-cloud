"""Read-only setup projection for the pre-provisioned 119 development database."""

from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from app.api.envelope import build_envelope
from app.core.config import Settings
from app.core.db import get_session
from app.ops.baseline_status import get_required_schema

router = APIRouter()
_REVISION = "candidate-schema-v1"


@lru_cache(maxsize=1)
def _heads() -> list[str]:
    return sorted(
        ScriptDirectory(str(Path(__file__).resolve().parents[3] / "migrations")).get_heads()
    )


def _schema_state(settings: Settings) -> str:
    # No setup credentials, row data, COUNT scans, writes or automatic migrations.
    with get_session(settings.database_url) as session:
        inspector = inspect(session.connection())
        tables = set(inspector.get_table_names())
        if not tables:
            return "pending"
        if not settings.internal_auth_token or "alembic_version" not in tables or not _heads():
            raise ValueError("incomplete candidate baseline")
        if sorted(session.scalars(text("SELECT version_num FROM alembic_version"))) != _heads():
            raise ValueError("migration mismatch")
        for table, columns in get_required_schema().items():
            if table not in tables or not set(columns) <= {
                column["name"] for column in inspector.get_columns(table)
            }:
                raise ValueError("schema mismatch")
        return "complete"


@router.get("/setup/v1/state", include_in_schema=False)
def candidate_state(request: Request) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    try:
        state = _schema_state(request.app.state.services.settings)
    except Exception:
        # Never disclose schema names, connection errors or credentials to a browser.
        return JSONResponse(
            build_envelope(
                status="error",
                error_code="setup.state_unavailable",
                message="installation state is unavailable",
                revision=_REVISION,
            ),
            status_code=503,
            headers=headers,
        )
    return JSONResponse(
        build_envelope(
            status="ok",
            message="development schema state loaded",
            revision=_REVISION,
            data={"installation_state": state, "setup_revision": _REVISION, "retry_allowed": False},
        ),
        headers=headers,
    )
