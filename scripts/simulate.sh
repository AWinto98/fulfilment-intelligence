#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${PGDATABASE:?Set PGDATABASE to the Phase 2 database}"
[[ "$PGDATABASE" =~ ^[a-zA-Z0-9_]+$ ]] || exit 2
root=$(cd "$(dirname "$0")/.." && pwd)
start=${1:-2017-04-03}
stop=${2:-2018-07-02}
python3 - "$start" "$stop" <<'PY'
import sys
from datetime import date
start, stop = map(date.fromisoformat, sys.argv[1:])
if not date(2017,4,3) <= start < stop <= date(2018,7,2):
    sys.exit("Expected 2017-04-03 <= start < exclusive stop <= 2018-07-02")
PY
mkdir -p "$root/artifacts/simulation"
cd "$(mktemp -d "$root/artifacts/simulation/$start-$stop.XXXXXXXX")"
printf '%s\n' "${PWD##*/}" > run_id.txt
echo "Run directory: $PWD"
psql -X -q -d "$PGDATABASE" -v start="$start" -v stop="$stop" -f "$root/sql/03_snapshots/run.sql"
shasum -a 256 "$root"/sql/0{3,4,5,6}_*/*.sql | sed 's|  .*/|  |' > code.sha256
