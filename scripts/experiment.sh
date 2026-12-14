#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export DYLD_FALLBACK_LIBRARY_PATH="$PWD/.venv/lib/python3.12/site-packages/sklearn/.dylibs:${DYLD_FALLBACK_LIBRARY_PATH:-}"
export PYTHONPATH="$PWD/src" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 VECLIB_MAXIMUM_THREADS=4 MKL_NUM_THREADS=4
export MPLCONFIGDIR="$PWD/.local/mpl" MLFLOW_DISABLE_AGENT_HINT=1 MLFLOW_DISABLE_TELEMETRY=true
export MLFLOW_TRACKING_URI="sqlite:///$PWD/artifacts/ml/tracking.db"
mkdir -p artifacts/ml
exec .venv/bin/python -u -m fulfilment.ml.experiment "$@"
