#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
pg_bin=${PGBIN:-}
if [[ -z "$pg_bin" ]]; then
    if pg_server=$(command -v postgres); then
        pg_bin=$(dirname "$pg_server")
    elif [[ -x /opt/homebrew/opt/postgresql@17/bin/postgres ]]; then
        pg_bin=/opt/homebrew/opt/postgresql@17/bin
    fi
fi
if [[ -z "$pg_bin" || ! -x "$pg_bin/initdb" || ! -x "$pg_bin/postgres" ]]; then
    echo 'Set PGBIN to the directory containing initdb and postgres.' >&2
    exit 1
fi

cd "$root"
mkdir -p "$root/.local/scratch"
work=$(mktemp -d "$root/.local/scratch/pg.XXXXXXXX")
cleanup() {
    if [[ -e "$work/data/postmaster.pid" ]]; then
        "$pg_bin/pg_ctl" -D "$work/data" -m fast -w stop || return 1
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
"$pg_bin/initdb" -D "$work/data" --username=api_test_owner --no-locale --encoding=UTF8 \
    --auth=trust --no-sync > "$work/init.log" 2>&1 || { cat "$work/init.log" >&2; exit 1; }

# Only the owner can reach this private Unix socket. Disable TCP entirely.
unset PGSERVICE PGHOSTADDR PGOPTIONS
export PGHOST="$work" PGUSER=api_test_owner PGDATABASE=postgres PGPORT=55432
"$pg_bin/pg_ctl" -D "$work/data" -l "$work/server.log" \
    -o "-h '' -k '$work' -p $PGPORT" -w start || { cat "$work/server.log" >&2; exit 1; }

run_sql() {
    local log=$1
    "$pg_bin/psql" -X -v ON_ERROR_STOP=1 > "$log" 2>&1 || { cat "$log" >&2; return 1; }
}

migration="$root/sql/08_api/migrate.sql"
run_sql "$work/migrate.log" < "$migration"

"$pg_bin/psql" -X -v reader_login=api_test_login -f "$root/sql/08_api/reader.sql" > "$work/login.log"
run_sql "$work/fixtures.log" <<'SQL'
CREATE SCHEMA raw;
CREATE TABLE raw.orders (order_id text);
CREATE SCHEMA evaluation;
CREATE TABLE evaluation.labels (order_id text, late boolean);

INSERT INTO api_data.runs VALUES
    ('fixture', 'fixture-source', 'fixture-features', 100, 'daily'),
    ('comparison', 'fixture-source', 'fixture-features', 100, 'daily');
INSERT INTO api_data.mornings (run_id, cutoff, eligible)
SELECT run_id, timestamp '2018-05-01 09:00:00' + day * interval '1 day',
       CASE WHEN day = 28 THEN 0 ELSE 256 END
FROM api_data.runs CROSS JOIN generate_series(0, 28) AS days(day);
INSERT INTO api_data.candidates
    (run_id, cutoff, order_id, deadline, age_hours, remaining_hours, approved_at, handoff_at,
     milestone, ambiguous, seller_count, seller_id, seller_n, seller_rate, market_rate, action)
SELECT run_id, cutoff, lpad(number::text, 5, '0'), cutoff + interval '39 hours', 24, 39,
       cutoff - interval '12 hours', NULL, 'Approved', false, 1,
       'seller-' || (number % 32), 25, 0.05, 0.06, 'Seller follow-up'
FROM api_data.mornings CROSS JOIN LATERAL generate_series(1, eligible) AS orders(number);
INSERT INTO api_data.rankings (run_id, cutoff, strategy, rank, order_id, score, reason)
SELECT run_id, cutoff, strategy, order_id::integer, order_id, 0, 'Synthetic queue reason'
FROM api_data.candidates CROSS JOIN (VALUES ('deadline'), ('milestone')) AS strategies(strategy);

DO $observability$
BEGIN
    UPDATE api_data.candidates
    SET handoff_at = cutoff + interval '1 second'
    WHERE run_id = 'fixture' AND cutoff = '2018-05-17T09:00:00' AND order_id = '00001';
    RAISE EXCEPTION 'a handoff after the cutoff was accepted';
EXCEPTION WHEN check_violation THEN
    NULL;
END;
$observability$;

ANALYZE api_data.runs, api_data.mornings, api_data.candidates, api_data.rankings;
SQL

run_sql "$work/reapply.log" < "$migration"
run_sql "$work/verify.log" < "$root/sql/08_api/verify.sql"
for expected in API_POSTGRES_VERIFIED rankings_pkey candidates_pkey candidates_seller_idx; do
    if ! grep -Fq "$expected" "$work/verify.log"; then
        cat "$work/verify.log" >&2
        echo "Missing verification result: $expected" >&2
        exit 1
    fi
done
grep -E 'Index( Only)? Scan|Execution Time|API_POSTGRES_VERIFIED' "$work/verify.log"
API_TEST_CLUSTER="$work" "$root/.venv/bin/python" -m pytest -q tests/api/test_load.py::test_isolated_postgres
echo 'PostgreSQL migration, reader grants, query plans, COPY and HTTP queries verified.'
