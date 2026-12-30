#!/bin/sh
# Use --network container:<api-name> for web/streamlit to reach API loopback.
set -eu
umask 077
# Container workflow is intentionally offline; no telemetry export.
unset FULFILMENT_LANGFUSE_URL HISTORY_PORT
export API_PORT="${API_PORT:-8000}" DEMO_PORT="${DEMO_PORT:-8000}"
export API_SQLITE="${API_SQLITE:-/data/demo.sqlite}" UI_SYNTHETIC_ONLY=1
case "${1:-api}" in
    api)
        exec python -m uvicorn fulfilment.api.main:create_app --factory \
            --host 127.0.0.1 --port "${API_PORT:-8000}" --no-access-log --no-proxy-headers
        ;;
    web)
        exec python -m uvicorn app.web:create_app --factory \
            --host 0.0.0.0 --port "${WEB_PORT:-5173}" --no-access-log --no-proxy-headers
        ;;
    streamlit)
        exec python -m streamlit run app/main.py --server.address 0.0.0.0 \
            --server.port "${UI_PORT:-8501}" --server.headless true \
            --server.fileWatcherType none --client.toolbarMode minimal --theme.base light
        ;;
    prepare-demo)
        exec python - <<'PYDEMO'
import os
from pathlib import Path
from scripts.check_investigations import build_sqlite, populate
path = Path(os.environ["API_SQLITE"])
if path.exists():
    raise SystemExit("Refusing to overwrite existing demo database")
build_sqlite(path, populate)
PYDEMO
        ;;
    *) echo 'Usage: api | web | streamlit | prepare-demo' >&2; exit 2 ;;
esac
