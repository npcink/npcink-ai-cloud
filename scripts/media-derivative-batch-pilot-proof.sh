#!/usr/bin/env bash
# Dedicated disposable PostgreSQL acceptance; does not read shared Cloud settings.
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "$0")/.." && pwd)
PG_BIN=${PG_BIN:?set PG_BIN to a PostgreSQL 16+ bin directory}
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}
SCALE_ITEMS=${NPCINK_TEST_MEDIA_BATCH_SCALE_ITEMS:-20}
case "$SCALE_ITEMS" in
    20|100|1000) ;;
    *) echo 'NPCINK_TEST_MEDIA_BATCH_SCALE_ITEMS must be 20, 100 or 1000' >&2; exit 2 ;;
esac
WORK=$(mktemp -d /tmp/npcink-media-pg.XXXXXX)
cleanup() {
    local rc=$?
    trap - EXIT
    if [[ -e "$WORK/data/postmaster.pid" ]]; then
        if ! "$PG_BIN/pg_ctl" -D "$WORK/data" -m fast -w stop; then
            echo "Could not stop acceptance PostgreSQL: $WORK" >&2
            exit 1
        fi
    fi
    rm -rf -- "$WORK"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd -- "$ROOT"
"$PG_BIN/initdb" -D "$WORK/data" -U media_fixture --locale=C --encoding=UTF8 \
    --auth-local=trust --auth-host=reject > "$WORK/initdb.log"
"$PG_BIN/pg_ctl" -D "$WORK/data" -l "$WORK/postgres.log" \
    -o "-c listen_addresses='' -k $WORK -p 5432" -w start
printf 'source: %s\n' "$(git rev-parse HEAD)"
if [[ -n "$(git status --porcelain)" ]]; then
    printf 'source includes working-tree changes\n'
fi
"$PG_BIN/postgres" --version
env -i PATH=/usr/bin:/bin "$PYTHON" - "$WORK" <<'PY'
import sys
import psycopg

with psycopg.connect(host=sys.argv[1], dbname="postgres", user="media_fixture", autocommit=True) as db:
    assert db.execute("SHOW listen_addresses").fetchone() == ("",)
    db.execute("CREATE DATABASE npcink_media_batch_test")
    db.execute("CREATE DATABASE npcink_media_batch_migration")
PY
URL="postgresql+psycopg://media_fixture@/npcink_media_batch"
env -i PATH=/usr/bin:/bin PYTHONNOUSERSITE=1 NPCINK_CLOUD_ENVIRONMENT=test \
    NPCINK_CLOUD_DATABASE_URL="${URL}_migration?host=$WORK" \
    "$PYTHON" -m alembic upgrade head
env -i PATH=/usr/bin:/bin PYTHONNOUSERSITE=1 NPCINK_CLOUD_ENVIRONMENT=test \
    NPCINK_CLOUD_DATABASE_URL="${URL}_migration?host=$WORK" \
    "$PYTHON" -m alembic downgrade 20261211_0093
env -i PATH=/usr/bin:/bin PYTHONNOUSERSITE=1 NPCINK_CLOUD_ENVIRONMENT=test \
    NPCINK_CLOUD_DATABASE_URL="${URL}_migration?host=$WORK" \
    "$PYTHON" -m alembic upgrade head
env -i PATH=/usr/bin:/bin PYTHONNOUSERSITE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TMPDIR="$WORK" \
    NPCINK_TEST_MEDIA_BATCH_SCALE_ITEMS="$SCALE_ITEMS" \
    NPCINK_TEST_MEDIA_BATCH_POSTGRES_URL="${URL}_test?host=$WORK" \
    "$PYTHON" -m pytest -q -rs -s \
    tests/integration/test_media_batch_postgres.py \
    tests/integration/test_media_batch_scale.py \
    tests/domain/test_runtime_run_lifecycle.py \
    tests/domain/test_runtime_artifact_coordination.py \
    tests/domain/test_runtime_artifact_coordination_characterization.py \
    tests/domain/test_media_derivative_processor.py \
    tests/workers/test_media_derivative_worker.py \
    tests/workers/test_runtime_queue_worker_schedule.py \
    tests/api/test_media_runtime_resources.py \
    tests/contract/test_media_artifact_lifecycle_coordination_contract.py
