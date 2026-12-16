#!/usr/bin/env bash
# Run the React workspace with an isolated demo API or existing local services.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export PYTHONPATH="$PWD/src:$PWD"
unset FULFILMENT_LANGFUSE_URL
python=.venv/bin/python
if [[ ! -f frontend/dist/index.html ]]; then
    echo 'Build the React client with npm --prefix frontend run build first.' >&2
    exit 1
fi
export DEMO_PORT=${DEMO_PORT:-8021}
case ${1:-demo} in
demo)
    unset HISTORY_PORT API_MODEL API_EXPLANATIONS
    export API_BACKEND=sqlite API_SQLITE=artifacts/api/ui-demo-v1.sqlite
    "$python" - <<'PY'
from pathlib import Path
import os, socket
from scripts.check_investigations import populate, build_sqlite
with socket.socket() as sock:
    sock.bind(("127.0.0.1", int(os.environ["DEMO_PORT"])))
db = Path(os.environ["API_SQLITE"])
if not db.exists():
    build_sqlite(db, populate)
PY
    API_PORT="$DEMO_PORT" scripts/api.sh &
    api=$!
    trap 'kill "$api" 2>/dev/null || true' EXIT
    for ((i=0; i<80; i++)); do
        kill -0 "$api"
        if curl -sf --max-time 1 "http://127.0.0.1:$DEMO_PORT/ready" >/dev/null; then break; fi
        sleep .15
    done
    kill -0 "$api"
    curl -sf --max-time 1 "http://127.0.0.1:$DEMO_PORT/ready" >/dev/null
    ;;
external) ;;
*) echo 'Usage: scripts/web.sh [demo|external]' >&2; exit 2 ;;
esac
"$python" -m uvicorn app.web:create_app --factory --host 127.0.0.1 --port "${WEB_PORT:-5173}" --no-access-log --no-proxy-headers
