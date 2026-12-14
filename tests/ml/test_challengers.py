import io
import json

import joblib
import numpy as np
import pandas as pd
import pytest
from scipy.special import expit, logit

from fulfilment.ml.challengers import _partition, fit_models, fit_scores, predict_scores
from fulfilment.ml.data import FEATURES


def snapshots(start, days):
    rng = np.random.default_rng(12)
    rows = 120 * days
    values = rng.normal(size=(rows, len(FEATURES)))
    frame = pd.DataFrame(values, columns=FEATURES)
    frame["cutoff"] = pd.date_range(start, periods=days).repeat(120) + pd.Timedelta(hours=9)
    frame["order_id"] = frame.cutoff.dt.strftime("%Y-%m-%d") + "-" + frame.index.astype(str)
    target = (frame[FEATURES[0]] > 0).astype(int)
    frame["deadline"] = frame.cutoff + pd.to_timedelta(np.where(target == 1, 12, 48), unit="h")
    frame["received_at"] = frame.cutoff + pd.Timedelta(hours=24)
    return frame, target


@pytest.fixture
def settings():
    return dict(family="xgboost", weighted=False, n_estimators=40, learning_rate=0.1,
                max_depth=3, min_child_weight=10)


def test_partitions_at_receipt_boundaries():
    train, y = snapshots("2017-10-01", 20)
    train["target"] = y
    # A receipt at the inner fit boundary is unavailable until after that fit.
    train.loc[0, "received_at"] = pd.Timestamp("2017-10-13")
    # Search may use results through the midnight before the calibration block.
    train.loc[1450, "received_at"] = pd.Timestamp("2017-10-17")
    early, search, refit, calibration, search_start, calibration_start = _partition(train)
    assert search_start == pd.Timestamp("2017-10-13 09:00")
    assert calibration_start == pd.Timestamp("2017-10-17 09:00")
    assert early.received_at.lt(search_start.normalize()).all()
    assert refit.received_at.lt(calibration_start.normalize()).all()
    assert 0 not in early.index and 0 in refit.index
    assert 1450 not in search.index and 1450 not in refit.index
    assert not set(early.order_id) & set(search.order_id)
    assert not set(refit.order_id) & set(calibration.order_id)


def test_challengers_are_reproducible_and_replay_frozen_scores(settings):
    train, y = snapshots("2017-10-01", 20)
    train = train.sample(frac=1, random_state=8)
    y = y.loc[train.index]
    val, target = snapshots("2017-11-01", 2)
    val = val.drop(columns="received_at").assign(target=target).sample(frac=1, random_state=9)

    scores, metadata = fit_scores(train, y, val, settings)
    assert set(scores) == {"xgb_rank", "lambda_rank", "tuned", "tuned_calibrated"}
    assert metadata["ranking_groups"] == 20
    assert metadata["tuned"]["trial_count"] == 8
    assert metadata["calibration"]["method"] == "sigmoid_log_odds"
    assert metadata["calibration"]["slope"] >= 0
    json.dumps(metadata, allow_nan=False)
    for values in scores.values():
        assert values.shape == (len(val),)
        assert np.isfinite(values).all()
    probability = scores["tuned"].astype(float)
    assert ((0 <= probability) & (probability <= 1)).all()
    calibration = metadata["calibration"]
    np.testing.assert_allclose(scores["tuned_calibrated"], expit(calibration["intercept"]
        + calibration["slope"] * logit(np.clip(probability, 1e-7, 1 - 1e-7))))

    bundle, refit_metadata = fit_models(train.sort_index(), y.sort_index(), settings)
    assert metadata == refit_metadata
    frozen = io.BytesIO()
    joblib.dump(bundle, frozen)
    frozen.seek(0)
    replay = predict_scores(joblib.load(frozen), val.assign(target=1 - val.target).iloc[::-1])
    for name in replay:
        np.testing.assert_array_equal(replay[name][::-1], scores[name])


def test_rejects_misaligned_and_missing_training_labels(settings):
    train, y = snapshots("2017-10-01", 5)
    with pytest.raises(ValueError, match="aligned binary targets"):
        fit_models(train, y.iloc[::-1], settings)
    with pytest.raises(ValueError, match="receipt times"):
        fit_models(train.drop(columns="received_at"), y, settings)
