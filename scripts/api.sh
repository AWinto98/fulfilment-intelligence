#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export PYTHONPATH="$PWD/src"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 VECLIB_MAXIMUM_THREADS=4 MKL_NUM_THREADS=4
export DYLD_FALLBACK_LIBRARY_PATH="$PWD/.venv/lib/python3.12/site-packages/sklearn/.dylibs:${DYLD_FALLBACK_LIBRARY_PATH:-}"
exec .venv/bin/python -m uvicorn fulfilment.api.main:create_app --factory --host 127.0.0.1 --port "${API_PORT:-8000}" --no-access-log --no-proxy-headers
