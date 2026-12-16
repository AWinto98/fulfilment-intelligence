#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export PYTHONPATH="$PWD/src:$PWD"
export API_PORT="${API_PORT:-8011}"
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
unset FULFILMENT_LANGFUSE_URL
python=.venv/bin/python
if [[ ${1:-demo} == demo ]]; then
    export UI_SYNTHETIC_ONLY=1
    "$python" - <<'PYPORT'
import os, socket
with socket.socket() as sock:
    try:
        sock.bind(("127.0.0.1", int(os.environ["API_PORT"])))
    except OSError:
        raise SystemExit("Demo API port unavailable. Choose a free API_PORT.")
PYPORT
    export API_BACKEND=sqlite API_SQLITE=artifacts/api/ui-demo-v1.sqlite
    unset API_EXPLANATIONS API_MODEL
    if [[ ! -f "$API_SQLITE" ]]; then
        "$python" -c 'from scripts.check_investigations import populate, build_sqlite, Path
import os
build_sqlite(Path(os.environ["API_SQLITE"]), populate)'
    fi
    scripts/api.sh &
    api=$!
    trap 'kill "$api" 2>/dev/null || true' EXIT
    "$python" - <<'PY'
import os, time, urllib.request
for _ in range(80):
    try:
        with urllib.request.urlopen("http://127.0.0.1:" + os.environ["API_PORT"] + "/ready", timeout=.5):
            break
    except OSError:
        time.sleep(.15)
else:
    raise SystemExit("The local API did not start.")
PY
    kill -0 "$api" || exit 1
elif [[ $1 == external ]]; then
    unset UI_SYNTHETIC_ONLY
else
    echo 'Usage: scripts/ui.sh [demo|external]' >&2
    exit 2
fi
"$python" -m streamlit run app/main.py --server.address 127.0.0.1 --server.port "${UI_PORT:-8501}" \
    --server.headless true --server.fileWatcherType none --client.toolbarMode minimal --theme.base light
