"""Exact, tree-path-dependent contributions for the v1 XGBoost score."""

import json

import numpy as np
import pandas as pd
from pandas.api.types import is_complex_dtype, is_numeric_dtype
from sklearn.pipeline import Pipeline
from xgboost import DMatrix, XGBClassifier
from xgboost.core import XGBoostError

from fulfilment.ml.data import FEATURES

MARGIN_ATOL = 1e-5
SCORE_ATOL = 1e-6


def _feature_values(frame: pd.DataFrame, stage: str) -> np.ndarray:
    if not isinstance(frame, pd.DataFrame) or list(frame.columns) != FEATURES:
        raise ValueError(f"{stage} must be a DataFrame with FEATURES in order")
    if any(not is_numeric_dtype(dtype) or is_complex_dtype(dtype) for dtype in frame.dtypes):
        raise ValueError(f"{stage} features must be real numeric values")
    values = frame.to_numpy(dtype=np.float64, na_value=np.nan, copy=True)
    if not np.isfinite(values).all():
        raise ValueError(f"{stage} features must be finite")
    return values


def contributions(model: Pipeline, X: pd.DataFrame) -> pd.DataFrame:
    """Return signed log-odds contributions, the bias, raw margin and v1 score."""
    values = _feature_values(X, "Input")
    if not isinstance(model, Pipeline) or len(model.steps) < 2:
        raise ValueError("Expected a fitted v1 preprocessing and XGBoost pipeline")
    estimator = model[-1]
    if not isinstance(estimator, XGBClassifier):
        raise ValueError("Expected an XGBClassifier")
    booster = estimator.get_booster()
    if booster.feature_names != FEATURES or list(getattr(model, "feature_names_in_", ())) != FEATURES:
        raise ValueError("Model feature names and order must match FEATURES")
    learner = json.loads(booster.save_config())["learner"]
    if (
        estimator.objective != "binary:logistic"
        or learner["objective"]["name"] != "binary:logistic"
        or learner["gradient_booster"]["name"] != "gbtree"
        or not np.array_equal(estimator.classes_, [0, 1])
    ):
        raise ValueError("Expected a binary:logistic XGBClassifier with a gbtree booster")

    transformed = model[:-1].transform(X)
    transformed_values = _feature_values(transformed, "Transformed")
    if not transformed.index.identical(X.index) or not np.array_equal(transformed_values, values):
        raise ValueError("v1 preprocessing must preserve row alignment and feature values")
    if X.empty:
        return pd.DataFrame(index=X.index, columns=[*FEATURES, "base_value", "margin", "score"], dtype=float)

    best_iteration = getattr(estimator, "best_iteration", None)
    iteration_range = (0, 0 if best_iteration is None else best_iteration + 1)
    try:
        before = model.predict_proba(X)
        margin = estimator.predict(transformed, output_margin=True).astype(np.float64)
        data = DMatrix(
            transformed, missing=estimator.missing, nthread=estimator.n_jobs,
            feature_types=estimator.feature_types, enable_categorical=estimator.enable_categorical,
        )
        shap = booster.predict(
            data, pred_contribs=True, approx_contribs=False, iteration_range=iteration_range,
        ).astype(np.float64)
        after = model.predict_proba(X)
    except XGBoostError as exc:
        raise ValueError("XGBoost could not score or explain these features") from exc
    if before.shape != (len(X), 2) or margin.shape != (len(X),):
        raise ValueError("Expected one binary prediction and raw margin per row")
    if shap.shape != (len(X), len(FEATURES) + 1):
        raise ValueError("Unexpected XGBoost contribution shape")
    if not np.isfinite(shap).all() or not np.isfinite(margin).all() or not np.isfinite(before).all():
        raise ValueError("Expected finite contributions, margins and scores")
    if not np.array_equal(before, after):
        raise ValueError("XGBoost predictions changed during explanation")
    if not np.allclose(shap.sum(axis=1), margin, rtol=0, atol=MARGIN_ATOL):
        raise ValueError("TreeSHAP contributions do not add up to the raw margin")
    score = before[:, 1]
    sigmoid = np.exp(-np.logaddexp(0, -margin))
    if not np.allclose(sigmoid, score, rtol=0, atol=SCORE_ATOL):
        raise ValueError("Sigmoid of the raw margin does not match the score")

    result = pd.DataFrame(shap, index=X.index, columns=[*FEATURES, "base_value"])
    result["margin"] = margin
    result["score"] = score
    return result
