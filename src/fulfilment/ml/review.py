"""Reproduce, compare, and explicitly select trusted local Phase 04 models."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from .data import FEATURES, matrix
from .metrics import evaluate
from .train import (
    FIXTURE_TOLERANCE, calibration_rows, digest, fit_model, fixture_scores, input_data, restore, save,
)
from .training_fixture import write_fixture

ARTIFACTS = ("candidate.joblib", "fixture.csv", "freeze.json")
MODEL_ID = re.compile(r"[0-9a-f]{32}|[0-9a-f]{64}")


@dataclass(frozen=True)
class ReviewedModel:
    path: Path
    metadata: dict
    fixture: pd.DataFrame
    fixture_risk: np.ndarray
    validation_risk: np.ndarray
    files: dict[str, str]

    @property
    def model_id(self) -> str:
        return self.metadata.get("run_id", self.files["freeze.json"])


def _check_id(model_id):
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id):
        raise ValueError("Invalid local model ID")
    return model_id


def _read(path):
    return json.loads(path.read_text())


def _hashes(path):
    return {name: digest(path / name) for name in ARTIFACTS}


def inspect(path, meta, val, synthetic):
    files = _hashes(path)
    frozen = _read(path / "freeze.json")
    if frozen.get("synthetic", False) is not synthetic:
        raise ValueError("Model input mode mismatch")
    _check_id(frozen.get("run_id", files["freeze.json"]))
    model, frozen = restore(path, meta)
    fixture = pd.read_csv(path / "fixture.csv")
    validation = matrix(val)
    wanted = validation.iloc[:12].to_numpy()
    actual = matrix(fixture[FEATURES]).to_numpy()
    if actual.shape != wanted.shape or not np.allclose(actual, wanted, rtol=1e-12, atol=1e-12):
        raise ValueError("Stored fixture differs from the matching validation rows")
    risk = model.predict_proba(validation)[:, 1]
    if len(risk) != len(validation) or not np.isfinite(risk).all() or ((risk < 0) | (risk > 1)).any():
        raise ValueError("Invalid validation scores")
    if files != _hashes(path):
        raise ValueError("Model files changed during verification")
    return ReviewedModel(path, frozen, fixture, risk[:len(actual)], risk, files)


def reproduce(model, train):
    replay = fit_model(train, model.metadata["selected"]["settings"], model.metadata["seed"])
    risk = fixture_scores(replay, model.fixture)
    if not np.allclose(risk, model.fixture_risk, rtol=0, atol=FIXTURE_TOLERANCE):
        raise ValueError("Refitted and restored fixture scores differ")
    return {
        "model_id": model.model_id,
        "mlflow_run_id": model.metadata["selected"].get("run_id"),
        "fixture_rows": len(risk),
        "absolute_tolerance": FIXTURE_TOLERANCE,
        "max_absolute_error": float(np.max(np.abs(risk - model.fixture_risk))),
    }


def _summary(model, val):
    metrics, bins, _ = evaluate(val, model.validation_risk)
    return {
        "model_id": model.model_id,
        "files": model.files,
        "metrics": metrics,
        "calibration": calibration_rows(bins),
    }


def comparison(candidate, current, val, meta, synthetic):
    return {
        "version": 1,
        "input": meta,
        "synthetic": synthetic,
        "feature_schema": FEATURES,
        "validation": {
            "start_inclusive": meta["train_end"],
            "end_exclusive": meta["validation_end"],
            "first_morning": str(val.cutoff.min().date()),
            "last_morning": str(val.cutoff.max().date()),
            "mornings": val.cutoff.nunique(),
            "rows": len(val),
            "daily_capacity": 100,
            "reentry": "daily",
        },
        "current": _summary(current, val) if current else None,
        "candidate": _summary(candidate, val),
    }


@contextmanager
def _registry_lock(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Keep lock inode stable across commands and process crashes.
    with (path / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _state(path):
    file = path / "selection.json"
    if not file.exists():
        return {"current": None, "previous": None}
    state = _read(file)
    if set(state) != {"current", "previous"} or state["current"] is None or state["current"] == state["previous"]:
        raise ValueError("Invalid local model selection state")
    for model_id in state.values():
        if model_id is not None:
            _check_id(model_id)
    return state


def _expected_card(card, report_sha, candidate, current):
    if (card.get("model_id") != candidate
            or card.get("current_model_id", "") != current
            or card.get("comparison_sha256") != report_sha
            or card.get("feature_schema") != FEATURES
            or card.get("decision") != "approve"
            or any(not isinstance(card.get(field), str) or not card[field].strip()
                   for field in ("reviewer", "rationale", "limitations"))):
        raise ValueError("Expected an approved model card matching the model, schema and comparison")


def _archived(registry, model_id, meta, val, synthetic):
    if model_id is None:
        return None
    path = registry / "models" / model_id
    report = _read(path / "comparison.json")
    if report["candidate"]["files"] != _hashes(path):
        raise ValueError("Archived model files differ from the reviewed comparison")
    current = report["current"]
    _expected_card(_read(path / "model-card.json"), digest(path / "comparison.json"),
                   model_id, current["model_id"] if current else None)
    model = inspect(path, meta, val, synthetic)
    if model.model_id != model_id:
        raise ValueError("Archived model identity mismatch")
    return model


def _select(registry, current, previous):
    with TemporaryDirectory(dir=registry) as staging:
        state = Path(staging) / "selection.json"
        save(state, {"current": current, "previous": previous})
        state.chmod(0o600)
        state.replace(registry / state.name)
    return _state(registry)


def promote(registry, candidate_path, report_path, card_path, meta, train, val, synthetic):
    with _registry_lock(registry):
        state = _state(registry)
        current = _archived(registry, state["current"], meta, val, synthetic)
        candidate = inspect(candidate_path, meta, val, synthetic)
        if candidate.model_id == state["current"]:
            raise ValueError("Candidate is already selected")
        report_bytes = report_path.read_bytes()
        report = json.loads(report_bytes)
        calculated = comparison(candidate, current, val, meta, synthetic)
        if report != calculated:
            raise ValueError("Comparison mismatch. Compare the candidate against the current selection again.")
        card_bytes = card_path.read_bytes()
        report_sha = hashlib.sha256(report_bytes).hexdigest()
        _expected_card(json.loads(card_bytes), report_sha, candidate.model_id, state["current"])
        reproduce(candidate, train)
        models = registry / "models"
        models.mkdir(exist_ok=True, mode=0o700)
        archive = models / candidate.model_id
        if archive.exists():
            archived = _archived(registry, candidate.model_id, meta, val, synthetic)
            if (archived.files != candidate.files or (archive / "comparison.json").read_bytes() != report_bytes
                    or (archive / "model-card.json").read_bytes() != card_bytes):
                raise ValueError("Existing archive carries a different approval")
        else:
            with TemporaryDirectory(dir=models) as staging:
                path = Path(staging)
                for name in ARTIFACTS:
                    shutil.copyfile(candidate.path / name, path / name)
                    (path / name).chmod(0o600)
                if _hashes(path) != candidate.files:
                    raise ValueError("Candidate files changed during promotion")
                (path / "comparison.json").write_bytes(report_bytes)
                (path / "model-card.json").write_bytes(card_bytes)
                for name in ("comparison.json", "model-card.json"):
                    (path / name).chmod(0o600)
                path.rename(archive)
        return _select(registry, candidate.model_id, state["current"])


def rollback(registry, current_id, meta, val, synthetic):
    with _registry_lock(registry):
        state = _state(registry)
        if state["current"] != current_id or state["previous"] is None:
            raise ValueError("Expected current selection with a previous model")
        _archived(registry, state["previous"], meta, val, synthetic)
        return _select(registry, state["previous"], state["current"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    fixture = modes.add_parser("fixture", help="write deterministic synthetic Phase 04 exports")
    fixture.add_argument("output", type=Path)
    for name in ("verify", "compare", "promote", "rollback"):
        command = modes.add_parser(name)
        command.add_argument("run", type=Path)
        if name in ("promote", "rollback"):
            command.add_argument("registry", type=Path)
        if name != "rollback":
            command.add_argument("candidate", type=Path)
        if name in ("compare", "promote"):
            command.add_argument("report", type=Path)
        if name == "compare":
            command.add_argument("--registry", type=Path, help="compare against its currently selected model")
        if name == "promote":
            command.add_argument("card", type=Path)
        if name == "rollback":
            command.add_argument("--expect-current", required=True)
        command.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    if args.mode == "fixture":
        write_fixture(args.output)
        return
    try:
        meta, (train, val, _, _) = input_data(args.run, args.synthetic)
        if args.mode == "promote":
            result = promote(args.registry, args.candidate, args.report, args.card, meta, train, val, args.synthetic)
        elif args.mode == "rollback":
            result = rollback(args.registry, args.expect_current, meta, val, args.synthetic)
        else:
            candidate = inspect(args.candidate, meta, val, args.synthetic)
            if args.mode == "verify":
                result = reproduce(candidate, train)
            else:
                current = None
                if args.registry is not None:
                    state = _state(args.registry)
                    current = _archived(args.registry, state["current"], meta, val, args.synthetic)
                result = comparison(candidate, current, val, meta, args.synthetic)
                with args.report.open("x") as report:
                    json.dump(result, report, indent=2, allow_nan=False)
                    report.write("\n")
        print(json.dumps(result, indent=2, allow_nan=False))
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    with threadpool_limits(limits=4):
        main()
