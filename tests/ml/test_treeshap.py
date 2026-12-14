"""Offline checks for the frozen v1 explanation contract."""

import numpy as np
import pandas as pd
import pytest
from xgboost import Booster

from fulfilment.ml.data import FEATURES
from fulfilment.ml.models import build
from fulfilment.ml.treeshap import MARGIN_ATOL, SCORE_ATOL, contributions


@pytest.fixture
def example():
    frame = pd.DataFrame(0.0, index=range(40), columns=FEATURES)
    frame["age_hours"] = np.arange(40, dtype=float)
    frame["remaining_hours"] = 24.0
    frame["seller_count"] = 1.0
    labels = (frame["age_hours"] >= 20).astype(int)
    model = build(
        "xgboost", {"max_depth": 2, "n_estimators": 6, "min_child_weight": 1,
                    "subsample": 1.0, "colsample_bytree": 1.0}, seed=17, threads=1,
    ).fit(frame, labels)
    rows = frame.iloc[[2, 37, 30]].set_axis(pd.Index(["b", "a", "b"], name="snapshot"))
    return model, rows


def test_tree_shap_reconstructs_margin_and_preserves_scores(example):
    model, rows = example
    scores = model.predict_proba(rows)
    result = contributions(model, rows)
    np.testing.assert_array_equal(scores, model.predict_proba(rows))
    np.testing.assert_array_equal(scores[:, 1], result["score"])
    pd.testing.assert_index_equal(result.index, rows.index)
    assert list(result.columns) == [*FEATURES, "base_value", "margin", "score"]
    assert result["age_hours"].iloc[0] < 0 < result["age_hours"].iloc[1]
    assert result["base_value"].nunique() == 1
    assert (result[["seller_n", "seller_rate_delta"]] == 0).all().all()
    np.testing.assert_array_equal(result["margin"], model[-1].predict(rows, output_margin=True))
    np.testing.assert_allclose(
        result[[*FEATURES, "base_value"]].sum(axis=1), result["margin"], rtol=0, atol=MARGIN_ATOL,
    )
    np.testing.assert_allclose(
        1 / (1 + np.exp(-result["margin"])), result["score"], rtol=0, atol=SCORE_ATOL,
    )
    pd.testing.assert_frame_equal(result, contributions(model, rows))


def test_tree_shap_explains_empty_frame(example):
    model, rows = example
    empty = rows.iloc[:0]
    result = contributions(model, empty)
    assert result.empty and list(result.columns) == [*FEATURES, "base_value", "margin", "score"]
    pd.testing.assert_index_equal(result.index, empty.index)


@pytest.mark.parametrize(
    "alter",
    [
        lambda rows: rows.to_numpy(),
        lambda rows: rows.iloc[:, ::-1],
        lambda rows: rows.assign(extra=0),
        lambda rows: rows.add_suffix("_wrong"),
        lambda rows: rows.drop(columns="seller_n"),
        lambda rows: rows.rename(columns={"seller_n": "seller_count"}),
        lambda rows: rows.assign(seller_n="0"),
        lambda rows: rows.assign(seller_n=1j),
        lambda rows: rows.assign(seller_n=np.nan),
        lambda rows: rows.assign(seller_n=np.inf),
    ],
)
def test_rejects_incompatible_raw_features(example, alter):
    model, rows = example
    with pytest.raises(ValueError, match="Input"):
        contributions(model, alter(rows))


@pytest.mark.parametrize(
    ("alter", "message"),
    [
        (lambda X: X.to_numpy(), "Transformed"),
        (lambda X: X.iloc[:, ::-1], "Transformed"),
        (lambda X: X.assign(seller_n=np.inf), "Transformed"),
        (lambda X: X.assign(seller_n="0"), "Transformed"),
        (lambda X: X.assign(seller_n=X["age_hours"]), "preserve"),
        (lambda X: X.iloc[::-1], "preserve"),
        (lambda X: X.reset_index(drop=True), "preserve"),
    ],
)
def test_rejects_incompatible_transformed_features(example, monkeypatch, alter, message):
    model, rows = example
    monkeypatch.setattr(model[0], "transform", alter)
    with pytest.raises(ValueError, match=message):
        contributions(model, rows)


def test_rejects_incompatible_classifiers_and_trained_feature_order(example, monkeypatch):
    model, rows = example
    with pytest.raises(ValueError, match="XGBClassifier"):
        contributions(build("logistic", {}, seed=17, threads=1), rows)
    with pytest.raises(ValueError, match="fit"):
        contributions(build("xgboost", {}, seed=17, threads=1), rows)
    monkeypatch.setattr(model[-1].get_booster(), "feature_names", FEATURES[::-1])
    with pytest.raises(ValueError, match="Model feature"):
        contributions(model, rows)


def test_rejects_incompatible_objective(example):
    model, rows = example
    labels = (rows["age_hours"] >= 20).astype(int)
    model.set_params(model__objective="binary:hinge").fit(rows, labels)
    with pytest.raises(ValueError, match="binary:logistic"):
        contributions(model, rows)


def test_checks_raw_margin_additivity(example, monkeypatch):
    model, rows = example
    original = Booster.predict

    def altered_predict(self, data, **options):
        values = original(self, data, **options)
        if options.get("pred_contribs"):
            values[:, -1] += 0.1
        return values

    monkeypatch.setattr(Booster, "predict", altered_predict)
    with pytest.raises(ValueError, match="add up"):
        contributions(model, rows)


def test_checks_link_against_independent_pipeline_score(example, monkeypatch):
    model, rows = example
    monkeypatch.setattr(model, "predict_proba", lambda X: np.full((len(X), 2), 0.5))
    with pytest.raises(ValueError, match="Sigmoid"):
        contributions(model, rows)


def test_detects_subtolerance_score_change(example, monkeypatch):
    model, rows = example
    original = model.predict_proba(rows)
    responses = iter((original, np.nextafter(original, np.float32(1))))
    monkeypatch.setattr(model, "predict_proba", lambda X: next(responses))
    with pytest.raises(ValueError, match="predictions changed"):
        contributions(model, rows)
