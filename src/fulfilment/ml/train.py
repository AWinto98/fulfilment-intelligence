"""Bounded validation-only search and a separate frozen-model evaluation."""
import argparse
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4

import joblib
import numpy as np
import optuna
import pandas as pd
from threadpoolctl import threadpool_limits

from .data import FEATURES, TEST_START, TEST_STOP, VALIDATION_START, load, matrix
from .metrics import evaluate
from .models import build, suggest
from .tracking import ROOT, RunProvenance, record

SEED = 1729
SELECTION = "maximize unique late orders, then median first-alert hours, then earliest trial"
FIXTURE_TOLERANCE = 1e-6


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False, default=str) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def input_data(run, synthetic=False):
    manifest = pd.read_csv(run / "manifest.csv")
    if len(manifest) != 1 or manifest.iloc[0].features != "features-v1":
        raise ValueError("Expected a single features-v1 simulation manifest")
    manifest = manifest.iloc[0]
    labels = run / "labels.csv" if synthetic else ROOT / "labels.csv"
    features = run / "features.csv"
    feature_hash, label_hash = digest(features), digest(labels)
    if synthetic:
        from .training_fixture import synthetic_exports

        expected_features, expected_labels = synthetic_exports()
        expected = [hashlib.sha256(data.encode()).hexdigest() for data in (expected_features, expected_labels)]
        source = hashlib.sha256((feature_hash + label_hash).encode()).hexdigest()
        if [feature_hash, label_hash] != expected or manifest.fingerprint != source:
            raise ValueError("Expected the generated synthetic fixture exports")
    else:
        source = (ROOT / "source.txt").read_text().strip()
        if manifest.fingerprint != source or manifest.days != 455:
            raise ValueError("Expected matching full Phase 3 run")
    frames = load(run, labels)
    if (digest(features), digest(labels)) != (feature_hash, label_hash):
        raise ValueError("Features or labels changed while reading the simulation")
    meta = dict(source=source, simulation=run.name, feature_hash=feature_hash, label_hash=label_hash,
                lock=digest(Path("uv.lock")), predictors=",".join(FEATURES),
                train_end=str(VALIDATION_START.date()), validation_end=str(TEST_START.date()),
                test_end=str(TEST_STOP.date()))
    return meta, frames


def fit_model(train, settings, seed, predictors=None):
    settings = dict(settings)
    family = settings.pop("family")
    weighted = settings.pop("weighted")
    weights = None
    if weighted:
        weights = 1 / train.groupby("order_id").order_id.transform("size")
        weights = (weights / weights.mean()).to_numpy()
    model = build(family, settings, seed, 4)
    predictors = matrix(train) if predictors is None else predictors
    model.fit(predictors, train.target.astype(int), model__sample_weight=weights)
    return model


def calibration_rows(bins):
    return bins.to_dict(orient="records")


def fit(args, train, val, meta):
    out = args.output
    if args.mode == "smoke":
        train = train.iloc[:30000]
        val = val.iloc[:15000]
    if train.target.nunique() != 2 or val.target.nunique() != 2:
        raise ValueError("Expected both outcomes in training and validation")
    provenance = RunProvenance(
        run_id=uuid4().hex, **meta, mode=args.mode, seed=args.seed,
        validation_first_morning=str(val.cutoff.min().date()),
        validation_last_morning=str(val.cutoff.max().date()),
        validation_mornings=val.cutoff.nunique(),
        feature_version="features-v1", synthetic=args.synthetic,
    )
    x, v = matrix(train), matrix(val)
    best, results = None, []
    budgets = {"logistic": 2, "forest": 4, "xgboost": 7, "lightgbm": 7}
    if args.synthetic:
        budgets = {"logistic": 2, "forest": 2}
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    for family, budget in budgets.items():
        study = optuna.create_study(direction="maximize",
            sampler=optuna.samplers.TPESampler(seed=args.seed, n_startup_trials=3))
        for flag in [False, True]:
            study.enqueue_trial({"equal_order_weight": flag})

        def objective(trial):
            nonlocal best
            weighted = trial.suggest_categorical("equal_order_weight", [False, True])
            params = suggest(trial, family)
            start = time.monotonic()
            settings = dict(family=family, weighted=weighted, **params)
            model = fit_model(train, settings, args.seed, x)
            scores = model.predict_proba(v)[:, 1]
            metrics, bins, _ = evaluate(val, scores)
            metrics["seconds"] = round(time.monotonic() - start, 3)
            key = (metrics["unique_late"], metrics["median_hours"])
            name = f"{family}-{trial.number}"
            bins.to_csv(out / (name + ".csv"), index=False)
            run_id = record(
                name, {**provenance.values(), **settings}, metrics, args.tracking,
                database=args.tracking_db,
                details={
                    "provenance": provenance.values(),
                    "feature_schema": FEATURES,
                    "parameters": settings,
                    "queue_policy": {"daily_capacity": 100, "reentry": "daily"},
                    "calibration": calibration_rows(bins),
                },
            )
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
    save(out / "freeze.json", dict(
        **provenance.values(), selection=SELECTION,
        model_sha256=digest(out / "candidate.joblib"), fixture_sha256=digest(out / "fixture.csv"),
        schema=FEATURES, selected=json.loads((out / "selected.json").read_text()),
    ))


def fixture_scores(model, fixture):
    if fixture.columns.tolist() != [*FEATURES, "risk"] or fixture.empty:
        raise ValueError("Model fixture schema or rows mismatch")
    stored = fixture["risk"].to_numpy()
    if not np.isfinite(stored).all() or ((stored < 0) | (stored > 1)).any():
        raise ValueError("Invalid stored fixture scores")
    scores = model.predict_proba(matrix(fixture[FEATURES]))[:, 1]
    if not np.allclose(scores, stored, atol=FIXTURE_TOLERANCE, rtol=0):
        raise ValueError("Model fixture scores mismatch")
    return scores


def restore(out, meta):
    """Only load trusted, locally produced joblib artifacts."""
    frozen = json.loads((out / "freeze.json").read_text())
    if (frozen.get("schema") != FEATURES or frozen.get("mode") != "train"
            or frozen.get("feature_version", "features-v1") != "features-v1"
            or any(frozen.get(k) != v for k, v in meta.items() if k != "mode")
            or digest(out / "candidate.joblib") != frozen.get("model_sha256")
            or ("fixture_sha256" in frozen and digest(out / "fixture.csv") != frozen["fixture_sha256"])):
        raise ValueError("Model, data or feature version mismatch")
    model = joblib.load(out / "candidate.joblib")
    fixture_scores(model, pd.read_csv(out / "fixture.csv"))
    return model, frozen


def score(args, test, meta):
    out = args.output
    if (out / "scores.csv").exists():
        raise ValueError("Already evaluated this candidate")
    model, frozen = restore(out, {**meta, "seed": args.seed})
    scores = model.predict_proba(matrix(test))[:, 1]
    metrics, bins, ranked = evaluate(test, scores)
    bins.to_csv(out / "calibration.csv", index=False)
    ranked.to_csv(out / "scores.csv", index=False)
    save(out / "heldout.json", metrics)
    record(
        "held-out", {**meta, "seed": args.seed, "run_id": frozen.get("run_id", frozen["model_sha256"]),
                     "model_sha256": frozen["model_sha256"]}, metrics, args.tracking,
        database=args.tracking_db,
        details={"feature_schema": FEATURES, "calibration": calibration_rows(bins)},
    )
    print(metrics)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["smoke", "train", "score"])
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--synthetic", action="store_true")
    tracking = parser.add_mutually_exclusive_group()
    tracking.add_argument("--no-tracking", dest="tracking", action="store_false")
    tracking.add_argument("--tracking-db", type=Path)
    args = parser.parse_args()
    if args.synthetic and args.mode == "score":
        parser.error("The fixture workflow uses validation comparison instead of held-out scoring")
    meta, (train, val, test, stats) = input_data(args.run, args.synthetic)
    if args.mode == "score":
        score(args, test, {**meta, "mode": "score"})
        save(args.output / "splits.json", stats)
    else:
        args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
        print(len(train), len(val), "train and validation rows")
        fit(args, train, val, meta)


if __name__ == "__main__":
    with threadpool_limits(limits=4):
        main()
