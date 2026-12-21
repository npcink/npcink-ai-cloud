from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from app.core.config import Settings


@dataclass(frozen=True)
class HotPathQuery:
    query_id: str
    purpose: str
    sql: str
    params: dict[str, object]
    expected_indexes: tuple[str, ...] = ()


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _build_queries(*, now: datetime, limit: int) -> list[HotPathQuery]:
    return [
        HotPathQuery(
            query_id="runtime_queue_claim_candidates",
            purpose="worker selects the oldest queued runs before claim/update",
            sql="""
                SELECT run_id
                FROM run_records
                WHERE status = 'queued'
                ORDER BY started_at ASC, run_id ASC
                LIMIT :limit
            """,
            params={"limit": limit},
            expected_indexes=("ix_run_records_status_started_run",),
        ),
        HotPathQuery(
            query_id="runtime_running_stale_diagnostics",
            purpose="runtime diagnostics and repair scan stale running runs",
            sql="""
                SELECT run_id
                FROM run_records
                WHERE status = 'running'
                  AND processing_started_at IS NOT NULL
                  AND processing_started_at <= :running_stale_before
                ORDER BY processing_started_at ASC, started_at ASC
                LIMIT :limit
            """,
            params={
                "running_stale_before": now - timedelta(minutes=15),
                "limit": limit,
            },
            expected_indexes=("ix_run_records_status_processing_started",),
        ),
        HotPathQuery(
            query_id="runtime_callback_due_diagnostics",
            purpose="callback worker and diagnostics scan due callback deliveries",
            sql="""
                SELECT run_id
                FROM run_records
                WHERE finished_at IS NOT NULL
                  AND callback_status = 'pending'
                  AND callback_next_attempt_at IS NOT NULL
                  AND callback_next_attempt_at <= :now
                ORDER BY callback_next_attempt_at ASC, finished_at ASC
                LIMIT :limit
            """,
            params={"now": now, "limit": limit},
            expected_indexes=("ix_run_records_callback_due",),
        ),
        HotPathQuery(
            query_id="runtime_callback_dispatching_recovery",
            purpose="callback worker recovers stale dispatching callback leases",
            sql="""
                SELECT run_id
                FROM run_records
                WHERE finished_at IS NOT NULL
                  AND callback_status = 'dispatching'
                  AND callback_last_attempt_at IS NOT NULL
                  AND callback_last_attempt_at <= :callback_stale_before
                ORDER BY callback_last_attempt_at ASC, finished_at ASC
                LIMIT :limit
            """,
            params={
                "callback_stale_before": now - timedelta(minutes=5),
                "limit": limit,
            },
            expected_indexes=("ix_run_records_callback_dispatching_lease",),
        ),
    ]


def _resolve_database_url(raw_database_url: str | None) -> str:
    if raw_database_url:
        return raw_database_url
    env_database_url = os.getenv("NPCINK_CLOUD_DATABASE_URL", "").strip()
    if env_database_url:
        return env_database_url
    return Settings().database_url


def _fetch_postgres_indexes(connection: Connection) -> set[str]:
    rows = connection.execute(
        text(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = current_schema()
              AND tablename IN ('run_records', 'provider_call_records')
            """
        )
    ).all()
    return {str(row[0]) for row in rows}


def _fetch_sqlite_indexes(connection: Connection) -> set[str]:
    index_names: set[str] = set()
    for table_name in ("run_records", "provider_call_records"):
        rows = connection.execute(text(f"PRAGMA index_list('{table_name}')")).all()
        index_names.update(str(row[1]) for row in rows if len(row) > 1)
    return index_names


def _fetch_available_indexes(connection: Connection, dialect_name: str) -> set[str]:
    if dialect_name == "postgresql":
        return _fetch_postgres_indexes(connection)
    if dialect_name == "sqlite":
        return _fetch_sqlite_indexes(connection)
    return set()


def _run_explain(
    connection: Connection,
    *,
    dialect_name: str,
    query: HotPathQuery,
    analyze: bool,
) -> list[str]:
    normalized_sql = " ".join(query.sql.split())
    if dialect_name == "postgresql":
        options = "ANALYZE, BUFFERS" if analyze else ""
        prefix = f"EXPLAIN ({options}) " if options else "EXPLAIN "
        rows = connection.execute(text(prefix + normalized_sql), query.params).all()
        return [str(row[0]) for row in rows]
    if dialect_name == "sqlite":
        rows = connection.execute(text("EXPLAIN QUERY PLAN " + normalized_sql), query.params).all()
        return [" | ".join(str(value) for value in row) for row in rows]
    rows = connection.execute(text("EXPLAIN " + normalized_sql), query.params).all()
    return [str(row[0]) for row in rows]


def _build_check_result(
    *,
    connection: Connection,
    dialect_name: str,
    available_indexes: set[str],
    query: HotPathQuery,
    analyze: bool,
) -> dict[str, object]:
    plan_lines = _run_explain(
        connection,
        dialect_name=dialect_name,
        query=query,
        analyze=analyze,
    )
    plan_text = "\n".join(plan_lines)
    expected_indexes = list(query.expected_indexes)
    available_expected_indexes = [
        index_name for index_name in expected_indexes if index_name in available_indexes
    ]
    plan_expected_indexes = [
        index_name for index_name in expected_indexes if index_name in plan_text
    ]
    return {
        "query_id": query.query_id,
        "purpose": query.purpose,
        "expected_indexes": expected_indexes,
        "expected_indexes_available": available_expected_indexes,
        "expected_indexes_missing": [
            index_name for index_name in expected_indexes if index_name not in available_indexes
        ],
        "expected_indexes_in_plan": plan_expected_indexes,
        "expected_indexes_not_in_plan": [
            index_name for index_name in expected_indexes if index_name not in plan_text
        ],
        "plan": plan_lines,
    }


def _format_text(report: dict[str, object]) -> str:
    lines = [
        f"Runtime hot path explain ({report['database_dialect']}, analyze={report['analyze']})",
        f"generated_at={report['generated_at']}",
        "",
    ]
    checks = report.get("checks")
    if isinstance(checks, list):
        for check in checks:
            if not isinstance(check, dict):
                continue
            lines.append(f"== {check.get('query_id')} ==")
            lines.append(f"purpose: {check.get('purpose')}")
            expected = check.get("expected_indexes")
            if expected:
                lines.append(f"expected_indexes: {', '.join(str(item) for item in expected)}")
                missing = check.get("expected_indexes_missing")
                if missing:
                    lines.append(f"missing_indexes: {', '.join(str(item) for item in missing)}")
                in_plan = check.get("expected_indexes_in_plan")
                if in_plan:
                    lines.append(f"indexes_in_plan: {', '.join(str(item) for item in in_plan)}")
            lines.append("plan:")
            plan = check.get("plan")
            if isinstance(plan, list):
                lines.extend(f"  {line}" for line in plan)
            lines.append("")
    return "\n".join(lines)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run EXPLAIN baselines for Cloud runtime hot path queries.",
    )
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--analyze", dest="analyze", action="store_true", default=True)
    parser.add_argument("--no-analyze", dest="analyze", action="store_false")
    parser.add_argument("--require-indexes", action="store_true")
    parser.add_argument("--require-plan-index-use", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    database_url = _resolve_database_url(args.database_url)
    engine = create_engine(database_url)
    now = _utc_now()
    checks: list[dict[str, object]] = []
    with engine.connect() as connection:
        dialect_name = connection.dialect.name
        available_indexes = _fetch_available_indexes(connection, dialect_name)
        for query in _build_queries(now=now, limit=max(1, args.limit)):
            checks.append(
                _build_check_result(
                    connection=connection,
                    dialect_name=dialect_name,
                    available_indexes=available_indexes,
                    query=query,
                    analyze=bool(args.analyze),
                )
            )

    report: dict[str, object] = {
        "contract_version": "runtime_hot_path_explain.v1",
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "database_dialect": engine.dialect.name,
        "analyze": bool(args.analyze),
        "checks": checks,
        "boundary": {
            "cloud_role": "runtime_performance_detail",
            "direct_wordpress_write": False,
            "contains_prompt_or_result_payloads": False,
            "contains_provider_secrets": False,
        },
    }
    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(_format_text(report))

    missing_index_checks = [
        check
        for check in checks
        if check.get("expected_indexes_missing")
    ]
    missing_plan_checks = [
        check
        for check in checks
        if check.get("expected_indexes") and check.get("expected_indexes_not_in_plan")
    ]
    if args.require_indexes and missing_index_checks:
        return 1
    if args.require_plan_index_use and missing_plan_checks:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
