#!/usr/bin/env bash
set -euo pipefail

# Also used by the standalone API PostgreSQL test harness.
start_release_postgres() {
    root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
    pg_bin=${PGBIN:-}
    if [[ -z "$pg_bin" ]]; then
        if command -v postgres >/dev/null; then
            pg_bin=$(dirname "$(command -v postgres)")
        elif command -v pg_config >/dev/null; then
            pg_bin=$(pg_config --bindir)
        else
            pg_bin=/opt/homebrew/opt/postgresql@17/bin
        fi
    fi
    for program in initdb postgres pg_ctl psql createdb pg_dump pg_restore; do
        if [[ ! -x "$pg_bin/$program" ]]; then
            echo 'Set PGBIN to a PostgreSQL installation containing the server and client tools.' >&2
            return 1
        fi
    done
    pg_bin=$(cd "$pg_bin" && pwd -P)
    release_python=${PYTHON_BIN:-"$root/.venv/bin/python"}
    if ! release_python=$(command -v "$release_python"); then
        echo 'Set PYTHON_BIN to the release Python environment.' >&2
        return 1
    fi
    release_python=$(cd "$(dirname "$release_python")" && pwd -P)/$(basename "$release_python")

    cd "$root"
    umask 077
    mkdir -p "$root/.local/scratch"
    work=$(mktemp -d "$root/.local/scratch/pg.XXXXXXXX")
    socket_link=
    trap cleanup_release_postgres EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM

    # Unix socket filenames have a short byte limit. The owner-only directory
    # under /tmp holds just a short symlink. All cluster files stay in .local.
    socket_link=$(mktemp -d /tmp/fulfilment-pg.XXXXXXXX)
    ln -s "$work" "$socket_link/pg.socket"

    # Clear libpq settings, including indirect host, service and session options.
    local variable
    for variable in ${!PG@}; do
        [[ "$variable" == PGBIN ]] || unset "$variable"
    done
    unset API_TEST_CLUSTER FULFILMENT_RETRIEVAL_DSN FULFILMENT_RETRIEVAL_TEST_DSN API_EXPLANATIONS
    touch "$work/pgpass"
    export LC_ALL=C
    export PGHOST="$socket_link/pg.socket" PGPORT=55432 PGUSER=api_test_owner PGDATABASE=postgres
    export PGCONNECT_TIMEOUT=5 PGAPPNAME=fulfilment-release PGPASSFILE="$work/pgpass"
    export PATH="$pg_bin:$(dirname "$release_python"):$PATH" PYTHONPATH="$root/src"
    export API_MODEL="$work/no-model" API_BRIEFINGS=fake FULFILMENT_TRACE=off

    "$pg_bin/initdb" -D "$work/data" --username="$PGUSER" --no-locale --encoding=UTF8 \
        --auth=trust --no-sync > "$work/init.log" 2>&1 || { cat "$work/init.log" >&2; return 1; }
    "$pg_bin/pg_ctl" -D "$PGHOST/data" -l "$work/server.log" \
        -o "-h '' -k '$PGHOST' -p $PGPORT" -w start || { cat "$work/server.log" >&2; return 1; }
    local socket_only
    socket_only=$(release_psql -Atc "SELECT inet_server_addr() IS NULL AND current_setting('listen_addresses') = ''")
    if [[ "$socket_only" != t ]]; then
        echo 'Expected a PostgreSQL connection over the private Unix socket with TCP disabled.' >&2
        return 1
    fi
}

cleanup_release_postgres() {
    if [[ -f "$work/data/postmaster.pid" ]]; then
        "$pg_bin/pg_ctl" -D "$PGHOST/data" -m fast -w stop || return 1
    fi
    if [[ -n "$socket_link" ]]; then
        if [[ -L "$socket_link/pg.socket" ]]; then
            unlink "$socket_link/pg.socket"
        fi
        rmdir "$socket_link"
    fi
    "$release_python" -c 'import shutil, sys; shutil.rmtree(sys.argv[1])' "$work"
}

release_psql() {
    "$pg_bin/psql" -X -q -v ON_ERROR_STOP=1 "$@"
}

release_replay() (
    mkdir "$1"
    cd "$1"
    release_psql -v start=2017-01-05 -v stop=2017-01-07 -f "$root/sql/03_snapshots/run.sql"
)

release_sql_checks() {
    local source_db=fulfilment_test restore_db=fulfilment_restore_test
    export PGDATABASE="$source_db"
    "$pg_bin/createdb" --template=template0 "$source_db"
    "$root/scripts/load_data.sh" "$root/tests/fixtures/olist"
    "$root/scripts/load_data.sh" "$root/tests/fixtures/olist"
    release_psql -v fixture=1 \
        -f "$root/sql/02_staging/build.sql" \
        -f "$root/tests/sql/02_edges.sql" \
        -f "$root/tests/sql/03_cases.sql" \
        -f "$root/tests/sql/03_replay.sql" \
        -f "$root/tests/sql/03_swaps.sql"
    echo 'Synthetic load, staging, snapshot and ranking assertions passed.'

    local replay="$work/synthetic-replay"
    release_replay "$replay"
    printf '%s\n' "${replay##*/}" > "$replay/run_id.txt"
    (cd "$root" && shasum -a 256 sql/0{3,4,5,6}_*/*.sql) > "$replay/code.sha256"
    "$release_python" "$root/scripts/check_simulation.py" "$replay"
    release_psql -f "$root/sql/08_api/migrate.sql"
    "$release_python" - "$replay" <<'PY'
from pathlib import Path
import sys

import psycopg
from fulfilment.api.load import load_run

with psycopg.connect() as conn:
    load_run(conn, Path(sys.argv[1]))
PY

    "$pg_bin/pg_dump" --format=custom --file="$work/fixture.dump" "$source_db"
    "$pg_bin/createdb" --template=template0 "$restore_db"
    "$pg_bin/pg_restore" --exit-on-error --single-transaction \
        --dbname="$restore_db" "$work/fixture.dump"
    PGDATABASE="$restore_db" release_psql -v fixture=1 -f "$root/tests/sql/02_grain.sql"
    PGDATABASE="$restore_db" release_replay "$work/restored-replay"
    local export_name
    for export_name in features ranks queue metrics outcomes paired later_due manifest; do
        cmp "$replay/$export_name.csv" "$work/restored-replay/$export_name.csv"
    done

    # Compare the original and restored raw records and reader-visible payload,
    # including timestamps, reasons, and the source fingerprint.
    local database
    for database in "$source_db" "$restore_db"; do
        release_psql -d "$database" -At > "$work/$database.rows" <<'SQL'
SELECT row_to_json(o) FROM raw.orders o ORDER BY order_id;
SELECT row_to_json(i) FROM raw.order_items i ORDER BY order_id, order_item_id;
SELECT row_to_json(s) FROM raw.sellers s ORDER BY seller_id;
SELECT row_to_json(m) FROM raw.load_manifest m;
SET ROLE fulfilment_reader;
SELECT row_to_json(r) FROM api.runs r ORDER BY run_id;
SELECT row_to_json(m) FROM api.mornings m ORDER BY run_id, cutoff;
SELECT row_to_json(c) FROM api.candidates c ORDER BY run_id, cutoff, order_id;
SELECT row_to_json(r) FROM api.rankings r ORDER BY run_id, cutoff, strategy, rank;
SQL
    done
    cmp "$work/$source_db.rows" "$work/$restore_db.rows"
    echo 'PostgreSQL restore verified in a fresh database (raw records, staging, replay and API reader rows).'

    local vector_available
    vector_available=$(release_psql -Atc "SELECT EXISTS (SELECT FROM pg_available_extensions WHERE name='vector')")
    if [[ "$vector_available" == t ]]; then
        "$pg_bin/createdb" --template=template0 fulfilment_vector_test
        FULFILMENT_RETRIEVAL_TEST_DSN='dbname=fulfilment_vector_test' \
            "$release_python" -m pytest -q -o cache_dir="$work/pytest-cache" --basetemp="$work/pytest-vector" \
            tests/retrieval/test_postgres.py::test_pgvector_exact_search_and_rebuild_in_scratch_database
    else
        echo 'Optional pgvector checks skipped (extension unavailable in this PostgreSQL installation).'
    fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    if [[ $# != 0 ]]; then
        echo 'Usage: scripts/release_sql.sh' >&2
        exit 2
    fi
    start_release_postgres
    "$pg_bin/postgres" --version
    release_sql_checks
    PYTHON_BIN="$release_python" PGBIN="$pg_bin" "$root/scripts/test_api_postgres.sh"
fi
