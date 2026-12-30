"""Optional, local SQLite tracking for aggregate Phase 04 experiment records."""

from dataclasses import asdict, dataclass
import os
from pathlib import Path
from urllib.parse import urlsplit
import warnings

ROOT = Path("artifacts/ml")
EXPERIMENT = "Morning risk"
Scalar = str | int | float | bool


@dataclass(frozen=True)
class RunProvenance:
    run_id: str
    source: str
    simulation: str
    mode: str
    seed: int
    feature_hash: str
    label_hash: str
    lock: str
    predictors: str
    train_end: str
    validation_end: str
    test_end: str
    validation_first_morning: str
    validation_last_morning: str
    validation_mornings: int
    feature_version: str
    synthetic: bool

    def values(self) -> dict[str, Scalar]:
        return asdict(self)


def record(
    name: str,
    params: dict[str, Scalar],
    metrics: dict[str, float],
    enabled: bool,
    *,
    database: Path | None = None,
    details: dict | None = None,
) -> str | None:
    if not enabled:
        return None
    client, run_id = None, None
    try:
        os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
        os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
        from mlflow import MlflowClient

        database = (database or ROOT / "tracking.db").resolve()
        database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        database.touch(mode=0o600, exist_ok=True)
        store = database.parent / f"{database.stem}-runs"
        store.mkdir(exist_ok=True, mode=0o700)
        client = MlflowClient(tracking_uri=f"sqlite:///{database}")
        experiment = client.get_experiment_by_name(EXPERIMENT)
        experiment_id = (
            experiment.experiment_id
            if experiment is not None
            else client.create_experiment(EXPERIMENT, artifact_location=store.as_uri())
        )
        # Legacy experiments may already point at an artifact directory. Accept local
        # paths only, even if the existing SQLite experiment was configured elsewhere.
        location = urlsplit(client.get_experiment(experiment_id).artifact_location)
        if location.scheme not in ("", "file") or location.netloc:
            raise ValueError("Expected local experiment artifact storage")
        run_id = client.create_run(experiment_id, run_name=name).info.run_id
        for key, value in params.items():
            client.log_param(run_id, key, value)
        for key, value in metrics.items():
            if value is not None:
                client.log_metric(run_id, key, value)
        if details is not None:
            client.log_dict(run_id, details, "aggregate.json")
        client.set_terminated(run_id)
    except Exception as exc:
        if client is not None and run_id is not None:
            try:
                client.set_terminated(run_id, "FAILED")
            except Exception:
                pass
        warnings.warn(
            f"Local tracking unavailable ({type(exc).__name__}). Using file records.",
            stacklevel=2,
        )
        return None
    return run_id
