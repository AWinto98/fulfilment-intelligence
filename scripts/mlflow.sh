#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
umask 077
tracking_db="${1:-artifacts/ml/tracking.db}"
if [[ "$tracking_db" != /* ]]; then
  tracking_db="$PWD/$tracking_db"
fi
export MLFLOW_DISABLE_TELEMETRY=true MLFLOW_DISABLE_AGENT_HINT=1 MPLCONFIGDIR="$PWD/.local/mpl"
exec .venv/bin/mlflow server --host 127.0.0.1 --port 5050 --workers 1 --backend-store-uri "sqlite:///$tracking_db" --no-serve-artifacts
