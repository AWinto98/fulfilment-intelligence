#!/usr/bin/env bash
# Run against a fresh, disposable database: PGDATABASE=fulfilment_test tests/test_ingestion.sh
set -euo pipefail

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
case "${PGDATABASE:-}" in
  *_test) [[ "$PGDATABASE" =~ ^[a-zA-Z0-9_]+$ ]] || fail "Use a plain test database name." ;;
  *) fail 'Set PGDATABASE explicitly to a disposable database ending in _test.' ;;
esac
export PGDATABASE
command -v psql >/dev/null || fail 'psql is required.'
command -v python3 >/dev/null || fail 'python3 is required.'
root=$(cd "$(dirname "$0")/.." && pwd)
sql() { psql --dbname="$PGDATABASE" -X -qAt -v ON_ERROR_STOP=1 "$@"; }
[[ "$(sql -c 'SELECT current_database()')" == "$PGDATABASE" ]] || fail 'Unexpected test database.'
[[ "$(sql -c "SELECT count(*) FROM pg_namespace WHERE nspname = 'raw'")" == 0 ]] ||
  fail 'The test database already contains raw; use a fresh database. No data was changed.'

work=$(mktemp -d "${TMPDIR:-/tmp}/fulfilment-ingestion.XXXXXX")
trap 'rm -rf "$work"' EXIT
fixtures="$root/tests/fixtures/olist"
load() { PGDATABASE="$PGDATABASE" bash "$root/scripts/load_data.sh" "$1"; }
assert_equal() { [[ "$1" == "$2" ]] || fail "$3 (expected $2, got $1)"; }
state() {
  # Include every field, including manifest timestamps, to catch partial changes.
  local table
  for table in orders order_items sellers load_manifest; do
    sql -c "SELECT '$table|' || count(*) || '|' || md5(COALESCE(string_agg(row_data, E'\\n' ORDER BY row_data), '')) FROM (SELECT row_to_json(t)::text AS row_data FROM raw.$table t) s"
  done
}
check_counts() {
  assert_equal "$(sql -c 'SELECT count(*) FROM raw.orders')" 4 'orders count'
  assert_equal "$(sql -c 'SELECT count(*) FROM raw.order_items')" 5 'order items count'
  assert_equal "$(sql -c 'SELECT count(*) FROM raw.sellers')" "$1" 'sellers count'
  assert_equal "$(sql -c "SELECT count(*) FROM raw.load_manifest WHERE orders_count = 4 AND order_items_count = 5 AND sellers_count = $1 AND fingerprint <> '' AND loaded_at IS NOT NULL")" 1 'complete manifest row'
  assert_equal "$(sql -c 'SELECT count(*) FROM raw.load_manifest')" 1 'manifest contains only the current batch'
}
reject_unchanged() {
  if load "$1" >"$work/rejected.log" 2>&1; then
    fail "$2 was accepted"
  fi
  assert_equal "$(state)" "$baseline" "$2 changed the published batch"
  printf 'PASS: rejected %s without changing data\n' "$2"
}

load "$fixtures"
check_counts 2
assert_equal "$(sql -c "SELECT seller_zip_code_prefix FROM raw.sellers WHERE seller_id = 'seller_a'")" 01001 'leading zero'
assert_equal "$(sql -c 'SELECT count(*) FROM raw.orders WHERE order_delivered_carrier_date IS NULL')" 2 'blank handoff'
baseline=$(state)
fingerprint=$(sql -c 'SELECT fingerprint FROM raw.load_manifest')
expected=$(python3 "$root/scripts/prepare_data.py" "$fixtures" | python3 -c 'import json, sys; print(json.load(sys.stdin)["fingerprint"])')
assert_equal "$fingerprint" "$expected" 'manifest fingerprint'
load "$fixtures"
assert_equal "$(state)" "$baseline" 'identical reload changed data or metadata'
printf 'PASS: valid batch and identical reload\n'

mkdir "$work/missing" "$work/reordered" "$work/malformed" "$work/changed"
for directory in missing reordered malformed changed; do
  cp "$fixtures/"*.csv "$work/$directory/"
done
rm "$work/missing/olist_sellers_dataset.csv"
reject_unchanged "$work/missing" 'missing source file'

python3 - "$work/reordered/olist_orders_dataset.csv" <<'PY'
import csv
import sys
path = sys.argv[1]
with open(path, newline='', encoding='utf-8') as source:
    rows = list(csv.reader(source))
rows[0][0], rows[0][1] = rows[0][1], rows[0][0]
with open(path, 'w', newline='', encoding='utf-8') as target:
    csv.writer(target).writerows(rows)
PY
reject_unchanged "$work/reordered" 'reordered header'
cp "$root/tests/fixtures/invalid/olist_orders_dataset.csv" "$work/malformed/olist_orders_dataset.csv"
reject_unchanged "$work/malformed" 'malformed CSV row'

python3 - "$work/changed/olist_sellers_dataset.csv" <<'PY'
import csv
import sys
with open(sys.argv[1], 'a', newline='', encoding='utf-8') as target:
    csv.writer(target).writerow(['synthetic_extra_seller', '12345', 'test city', 'SP'])
PY
# Force an error during publication, after the old rows have been deleted.
sql -c "ALTER TABLE raw.sellers ADD CONSTRAINT reject_extra CHECK (seller_id <> 'synthetic_extra_seller')"
reject_unchanged "$work/changed" 'database constraint failure'
grep -q 'reject_extra' "$work/rejected.log" || fail 'expected the test constraint to fail'
sql -c "ALTER TABLE raw.sellers DROP CONSTRAINT reject_extra"
load "$work/changed"
check_counts 3
[[ "$(sql -c 'SELECT fingerprint FROM raw.load_manifest')" != "$fingerprint" ]] ||
  fail 'changed batch retained the original fingerprint'
printf 'PASS: changed batch replaced data and manifest\n'
printf 'All ingestion integration checks passed. Test data remains in %s.\n' "$PGDATABASE"
