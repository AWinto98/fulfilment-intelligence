"""Small, seeded model families for the numeric cutoff-visible feature table."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

FAMILIES = ("logistic", "forest", "xgboost", "lightgbm")


def _finite_frame(features: pd.DataFrame) -> pd.DataFrame:
    """Fail explicitly instead of silently dropping or imputing feature values."""
    if not isinstance(features, pd.DataFrame):
        raise TypeError("Model input must be a numeric pandas DataFrame")
    if not all(pd.api.types.is_numeric_dtype(dtype) for dtype in features.dtypes):
        raise ValueError("Model features must all be numeric")
    try:
        finite = np.isfinite(features.to_numpy(dtype=float)).all()
    except (TypeError, ValueError) as exc:
        raise ValueError("Model features must all be finite") from exc
    if not finite:
        raise ValueError("Model features must all be finite")
    return features


def build(family: str, params: dict, seed: int, threads: int) -> Pipeline:
    """Build an unfitted pipeline; fit with ``model__sample_weight=weights``.

    Parameters are estimator parameters, without a ``model__`` prefix. Thread
    and random-state controls belong to this factory and cannot be overridden
    through ``params``. Native BLAS thread limits are managed by the caller.
    """
    if family not in FAMILIES:
        raise ValueError(f"Unknown model family {family!r}; choose from {FAMILIES}")
    if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
        raise ValueError("threads must be a positive integer")
    thread_count = min(threads, 4)
    options = dict(params)
    for controlled in ("n_jobs", "nthread", "num_threads", "random_state", "seed", "random_seed"):
        if controlled in options:
            raise ValueError(f"{controlled} is controlled by build's seed/threads arguments")
    steps = [("finite", FunctionTransformer(_finite_frame, validate=False))]
    if family == "logistic":
        settings = {"alpha": 1.0, "solver": "lbfgs", "max_iter": 300}
        settings.update(options)
        model = LogisticRegression(**settings, random_state=seed)
        steps.append(("scale", StandardScaler()))
    elif family == "forest":
        settings = {
            "n_estimators": 40, "max_depth": 8, "min_samples_leaf": 10,
            "max_features": "sqrt", "bootstrap": True, "max_samples": 0.2,
        }
        settings.update(options)
        if not isinstance(settings["max_samples"], float) or not 0 < settings["max_samples"] <= 0.25:
            raise ValueError("forest max_samples must be a fraction in (0, 0.25]")
        model = RandomForestClassifier(**settings, random_state=seed, n_jobs=thread_count)
    elif family == "xgboost":
        from xgboost import XGBClassifier

        settings = {
            "n_estimators": 60, "max_depth": 3, "learning_rate": 0.1,
            "min_child_weight": 10, "subsample": 0.8, "colsample_bytree": 0.8,
            "tree_method": "hist", "objective": "binary:logistic",
            "eval_metric": "logloss", "verbosity": 0,
        }
        settings.update(options)
        model = XGBClassifier(**settings, random_state=seed, n_jobs=thread_count)
    else:
        from lightgbm import LGBMClassifier

        settings = {
            "n_estimators": 60, "max_depth": 4, "num_leaves": 15,
            "learning_rate": 0.1, "min_child_samples": 30,
            "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8,
            "objective": "binary", "verbosity": -1,
            "deterministic": True, "force_col_wise": True,
        }
        settings.update(options)
        model = LGBMClassifier(**settings, random_state=seed, n_jobs=thread_count)
    return Pipeline([*steps, ("model", model)])


def suggest(trial, family: str) -> dict:
    """Suggest a deliberately small, CPU-friendly Optuna search space."""
    if family == "logistic":
        return {"alpha": trial.suggest_float("alpha", 0.1, 100.0, log=True)}
    if family == "forest":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 30, 60, step=10),
            "max_depth": trial.suggest_int("max_depth", 5, 9),
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 10, 50, step=10),
            "max_samples": trial.suggest_float("max_samples", 0.1, 0.25),
        }
    if family == "xgboost":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 40, 80, step=20),
            "max_depth": trial.suggest_int("max_depth", 2, 4),
            "learning_rate": trial.suggest_float("learning_rate", 0.05, 0.2, log=True),
            "min_child_weight": trial.suggest_float("min_child_weight", 5, 30),
        }
    if family == "lightgbm":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 40, 80, step=20),
            "max_depth": trial.suggest_int("max_depth", 3, 5),
            "num_leaves": trial.suggest_int("num_leaves", 7, 15),
            "learning_rate": trial.suggest_float("learning_rate", 0.05, 0.2, log=True),
            "min_child_samples": trial.suggest_int("min_child_samples", 20, 100, step=20),
        }
    raise ValueError(f"Unknown model family {family!r}; choose from {FAMILIES}")
