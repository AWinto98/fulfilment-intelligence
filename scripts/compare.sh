#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
cd "${1:?Provide the scored model directory}"
fingerprint=$(psql -XAt -d "${PGDATABASE:?Set PGDATABASE}" -c 'SELECT fingerprint FROM raw.load_manifest')
python3 - "$fingerprint" <<'PY'
import json,sys
with open('freeze.json') as stream:
    if json.load(stream)['source'] != sys.argv[1]:
        sys.exit('Database batch changed')
PY
psql -X -q -d "$PGDATABASE" -f "$root/sql/07_modelling/compare.sql"
