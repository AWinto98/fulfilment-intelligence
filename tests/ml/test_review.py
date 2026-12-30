import json
from types import SimpleNamespace

import pytest
from threadpoolctl import threadpool_limits

from fulfilment.ml import review
from fulfilment.ml.data import FEATURES
from fulfilment.ml.train import digest, fit, input_data, save
from fulfilment.ml.training_fixture import write_fixture


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    root = tmp_path_factory.mktemp("model-review")
    run = root / "exports"
    write_fixture(run)
    meta, (train, val, _, _) = input_data(run, synthetic=True)
    models = []
    with threadpool_limits(limits=4):
        for seed in (1729, 28):
            path = root / f"candidate-{seed}"
            path.mkdir()
            fit(SimpleNamespace(
                output=path, mode="train", seed=seed, synthetic=True, tracking=False, tracking_db=None,
            ), train, val, meta)
            models.append(review.inspect(path, meta, val, True))
    return run, meta, train, val, *models


def _approve(tmp_path, report, name):
    path = tmp_path / f"{name}-comparison.json"
    card = tmp_path / f"{name}-card.json"
    save(path, report)
    save(card, {
        "model_id": report["candidate"]["model_id"],
        "current_model_id": report["current"]["model_id"] if report["current"] else None,
        "comparison_sha256": digest(path),
        "feature_schema": FEATURES,
        "decision": "approve",
        "reviewer": "Fixture review",
        "rationale": "Exercise the local selection workflow",
        "limitations": "Synthetic validation",
    })
    return path, card


def test_same_validation_replay_promotion_and_rollback(trained, tmp_path):
    _, meta, train, val, baseline, candidate = trained
    with threadpool_limits(limits=4):
        replay = review.reproduce(candidate, train)
        assert replay["fixture_rows"] == 12
        assert replay["max_absolute_error"] <= replay["absolute_tolerance"]
        registry = tmp_path / "registry"
        initial = review.comparison(baseline, None, val, meta, True)
        report, card = _approve(tmp_path, initial, "initial")
        assert review.promote(registry, baseline.path, report, card, meta, train, val, True) == {
            "current": baseline.model_id, "previous": None,
        }

        paired = review.comparison(candidate, baseline, val, meta, True)
        assert paired["validation"]["rows"] == 155
        assert paired["current"]["metrics"]["used"] == paired["candidate"]["metrics"]["used"]
        assert paired["candidate"]["metrics"]["used"] < 155
        report, card = _approve(tmp_path, paired, "candidate")
        with pytest.raises(ValueError, match="matching"):
            invalid_card = json.loads(card.read_text())
            save(card, {**invalid_card, "feature_schema": ["future_label"]})
            review.promote(registry, candidate.path, report, card, meta, train, val, True)
        save(card, invalid_card)
        assert review.promote(registry, candidate.path, report, card, meta, train, val, True) == {
            "current": candidate.model_id, "previous": baseline.model_id,
        }
        assert (registry / "models" / baseline.model_id / "candidate.joblib").stat().st_mode & 0o777 == 0o600

        with pytest.raises(ValueError, match="Comparison mismatch"):
            report, card = _approve(tmp_path, initial, "stale")
            review.promote(registry, baseline.path, report, card, meta, train, val, True)
        with pytest.raises(ValueError, match="Expected current"):
            review.rollback(registry, baseline.model_id, meta, val, True)
        (registry / "models" / candidate.model_id / "candidate.joblib").write_bytes(b"corrupt")
        assert review.rollback(registry, candidate.model_id, meta, val, True) == {
            "current": baseline.model_id, "previous": candidate.model_id,
        }
        with pytest.raises(ValueError, match="Archived model files"):
            review.rollback(registry, baseline.model_id, meta, val, True)


@pytest.mark.parametrize("field,value", [
    ("feature_version", "features-v2"), ("schema", ["future_label"]), ("label_hash", "wrong"),
])
def test_reject_incompatible_frozen_metadata_before_joblib(trained, tmp_path, monkeypatch, field, value):
    _, meta, _, val, baseline, _ = trained
    for name in review.ARTIFACTS:
        (tmp_path / name).write_bytes((baseline.path / name).read_bytes())
    save(tmp_path / "freeze.json", {**baseline.metadata, field: value})

    def untrusted_load(*args):
        pytest.fail("incompatible artifact was unpickled")

    monkeypatch.setattr("joblib.load", untrusted_load)
    with pytest.raises(ValueError, match="feature version mismatch"):
        review.inspect(tmp_path, meta, val, True)


def test_fixture_training_rejects_any_other_exports(trained, tmp_path):
    run, *_ = trained
    for path in run.iterdir():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    with (tmp_path / "features.csv").open("a") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="generated synthetic fixture"):
        input_data(tmp_path, synthetic=True)
