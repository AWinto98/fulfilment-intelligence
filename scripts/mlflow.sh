#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
export MLFLOW_DISABLE_TELEMETRY=true MLFLOW_DISABLE_AGENT_HINT=1 MPLCONFIGDIR="$PWD/.local/mpl"
exec .venv/bin/mlflow server --host 127.0.0.1 --port 5050 --workers 1 --backend-store-uri "sqlite:///$PWD/artifacts/ml/tracking.db" --no-serve-artifacts
