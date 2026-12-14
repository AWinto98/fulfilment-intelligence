"""Bounded validation-only search and a separate frozen-model evaluation."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import warnings

import joblib
import numpy as np
import optuna
import pandas as pd
from threadpoolctl import threadpool_limits

from .data import FEATURES, load, matrix
from .metrics import evaluate
from .models import build, suggest

ROOT = Path("artifacts/ml")
SEED = 1729
SELECTION = "maximize unique late orders, then median first-alert hours, then earliest trial"


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False, default=str) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def record(name, params, metrics, files, enabled):
    if not enabled:
        return None
    try:
        import mlflow
        mlflow.set_tracking_uri("sqlite:///" + str((ROOT / "tracking.db").resolve()))
        mlflow.set_experiment("Morning risk")
        with mlflow.start_run(run_name=name) as run:
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
            for path in files:
                mlflow.log_artifact(str(path))
            return run.info.run_id
    except Exception as exc:
        warnings.warn(f"Local tracking unavailable ({type(exc).__name__}). Using file records.")
        return None


def fit(args, train, val, meta):
    out = args.output
    if args.mode == "smoke":
        train = train.iloc[:30000]
        val = val.iloc[:15000]
    x, v = matrix(train), matrix(val)
    weights = 1 / train.groupby("order_id").order_id.transform("size")
    weights = (weights / weights.mean()).to_numpy()
    best, results = None, []
    budgets = {"logistic": 2, "forest": 4, "xgboost": 7, "lightgbm": 7}
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    for family, budget in budgets.items():
        study = optuna.create_study(direction="maximize",
            sampler=optuna.samplers.TPESampler(seed=SEED, n_startup_trials=3))
        for flag in [False, True]:
            study.enqueue_trial({"equal_order_weight": flag})

        def objective(trial):
            nonlocal best
            weighted = trial.suggest_categorical("equal_order_weight", [False, True])
            params = suggest(trial, family)
            start = time.monotonic()
            model = build(family, params, SEED, 4)
            model.fit(x, train.target.astype(int), model__sample_weight=weights if weighted else None)
            scores = model.predict_proba(v)[:, 1]
            metrics, bins, _ = evaluate(val, scores)
            metrics["seconds"] = round(time.monotonic() - start, 3)
            key = (metrics["unique_late"], metrics["median_hours"])
            name = f"{family}-{trial.number}"
            path = out / (name + ".csv")
            bins.to_csv(path, index=False)
            settings = dict(family=family, weighted=weighted, **params)
            run_id = record(name, {**meta, **settings}, metrics, [path], args.tracking)
            result = dict(name=name, run_id=run_id, settings=settings, **metrics)
            results.append(result)
            save(out / "trials.json", results)
            print(name, key, metrics["seconds"], "s")
            if best is None or key > best:
                best = key
                joblib.dump(model, out / "candidate.joblib")
                save(out / "selected.json", result)
                fixture = v.iloc[:12].copy()
                fixture["risk"] = scores[:12]
                fixture.to_csv(out / "fixture.csv", index=False)
            return key[0] + key[1] / (1 + key[1])

        study.optimize(objective, n_trials=1 if args.mode == "smoke" else budget)
    save(out / "freeze.json", dict(**meta, selection=SELECTION, model_sha256=digest(out / "candidate.joblib"),
                                    schema=FEATURES, selected=json.loads((out / "selected.json").read_text())))


def restore(out, meta):
    """Only load trusted, locally produced joblib artifacts."""
    frozen = json.loads((out / "freeze.json").read_text())
    if (frozen["schema"] != FEATURES or frozen["mode"] != "train"
            or any(frozen[k] != v for k, v in meta.items() if k != "mode")
            or digest(out / "candidate.joblib") != frozen["model_sha256"]):
        raise ValueError("Model, data or feature version mismatch")
    model = joblib.load(out / "candidate.joblib")
    fixture = pd.read_csv(out / "fixture.csv")
    np.testing.assert_allclose(model.predict_proba(fixture[FEATURES])[:, 1], fixture.risk, atol=1e-6)
    return model, frozen


def score(args, test, meta):
    out = args.output
    if (out / "scores.csv").exists():
        raise ValueError("Already evaluated this candidate")
    model, frozen = restore(out, meta)
    scores = model.predict_proba(matrix(test))[:, 1]
    metrics, bins, ranked = evaluate(test, scores)
    bins.to_csv(out / "calibration.csv", index=False)
    ranked.to_csv(out / "scores.csv", index=False)
    save(out / "heldout.json", metrics)
    record("held-out", {**meta, "model_sha256": frozen["model_sha256"]}, metrics,
           [out / f for f in ("freeze.json", "calibration.csv", "candidate.joblib")], args.tracking)
    print(metrics)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["smoke", "train", "score"])
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--no-tracking", dest="tracking", action="store_false")
    args = parser.parse_args()
    source = (ROOT / "source.txt").read_text().strip()
    manifest = pd.read_csv(args.run / "manifest.csv").iloc[0]
    if manifest.fingerprint != source or manifest.days != 455 or manifest.features != "features-v1":
        raise ValueError("Expected matching full Phase 3 run")
    labels = ROOT / "labels.csv"
    meta = dict(source=source, simulation=args.run.name, mode=args.mode, seed=SEED,
                feature_hash=digest(args.run / "features.csv"), label_hash=digest(labels),
                lock=digest(Path("uv.lock")), predictors=",".join(FEATURES),
                train_end="2018-01-01", validation_end="2018-04-02", test_end="2018-07-02")
    train, val, test, stats = load(args.run, labels)
    if args.mode == "score":
        score(args, test, meta)
        save(args.output / "splits.json", stats)
    else:
        args.output.mkdir(parents=True, exist_ok=False)
        print(len(train), len(val), "train and validation rows")
        fit(args, train, val, meta)


if __name__ == "__main__":
    with threadpool_limits(limits=4):
        main()
