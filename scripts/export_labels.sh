#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p artifacts/ml
psql -X -q -v ON_ERROR_STOP=1 -d "${PGDATABASE:?Set PGDATABASE}" <<'SQL'
BEGIN ISOLATION LEVEL REPEATABLE READ;
\i sql/07_modelling/labels.sql
\copy (SELECT * FROM labels ORDER BY order_id) TO 'artifacts/ml/labels.csv' CSV HEADER
\copy (SELECT fingerprint FROM raw.load_manifest) TO 'artifacts/ml/source.txt'
COMMIT;
SQL
