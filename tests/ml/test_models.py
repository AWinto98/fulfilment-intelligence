"""Offline model factory checks using only tiny synthetic feature frames."""

import joblib
import numpy as np
import optuna
import pandas as pd
import pytest
from sklearn.datasets import make_classification
from sklearn.pipeline import Pipeline

from fulfilment.ml.models import FAMILIES, build, suggest


@pytest.fixture
def sample():
    features, labels = make_classification(
        n_samples=180, n_features=12, n_informative=6, random_state=17,
    )
    return pd.DataFrame(features, columns=[f"feature_{i}" for i in range(12)]), labels


@pytest.mark.parametrize("family", FAMILIES)
def test_weighted_fit_reload_and_repeatability(family, sample, tmp_path):
    features, labels = sample
    weights = np.where(labels == 1, 2.0, 1.0)
    model = build(family, {}, seed=29, threads=1)
    assert isinstance(model, Pipeline)
    assert model.steps[-1][0] == "model"
    model.fit(features, labels, model__sample_weight=weights)
    scores = model.predict_proba(features)[:, 1]
    assert scores.shape == (len(features),)
    assert np.isfinite(scores).all()
    assert ((scores >= 0) & (scores <= 1)).all()
    artifact = tmp_path / f"{family}.joblib"
    joblib.dump(model, artifact)
    restored = joblib.load(artifact)
    np.testing.assert_array_equal(scores, restored.predict_proba(features)[:, 1])
    repeated = build(family, {}, seed=29, threads=1)
    repeated.fit(features, labels, model__sample_weight=weights)
    np.testing.assert_array_equal(scores, repeated.predict_proba(features)[:, 1])


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("invalid", [np.nan, np.inf, -np.inf, "invalid"])
def test_rejects_nonfinite_or_nonnumeric_features(family, invalid, sample):
    features, labels = sample
    features = features.astype(object) if isinstance(invalid, str) else features.copy()
    features.iloc[0, 0] = invalid
    with pytest.raises(ValueError, match="numeric|finite"):
        build(family, {}, seed=1, threads=1).fit(features, labels)


@pytest.mark.parametrize("family", FAMILIES)
def test_suggested_parameters_build(family):
    study = optuna.create_study(sampler=optuna.samplers.RandomSampler(seed=4))
    model = build(family, suggest(study.ask(), family), seed=4, threads=12)
    estimator = model.named_steps["model"]
    if family != "logistic":
        assert estimator.n_jobs == 4
    if family == "forest":
        assert 30 <= estimator.n_estimators <= 60
        assert estimator.max_samples <= 0.25
    assert ("scale" in model.named_steps) == (family == "logistic")


def test_rejects_unknown_families_and_control_overrides():
    with pytest.raises(ValueError, match="Unknown model family"):
        build("other", {}, seed=1, threads=1)
    with pytest.raises(ValueError, match="Unknown model family"):
        suggest(None, "other")
    with pytest.raises(ValueError, match="controlled"):
        build("xgboost", {"n_jobs": 99}, seed=1, threads=1)
    with pytest.raises(ValueError, match="threads"):
        build("forest", {}, seed=1, threads=0)
    with pytest.raises(ValueError, match="max_samples"):
        build("forest", {"max_samples": 0.5}, seed=1, threads=1)
