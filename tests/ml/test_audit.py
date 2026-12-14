"""Small frozen-run reconstruction with two competing queues."""
import hashlib
import json

import pandas as pd
import pytest

from fulfilment.ml import audit


@pytest.fixture
def exports(tmp_path, monkeypatch):
    morning = pd.Timestamp("2018-04-02 09:00")
    monkeypatch.setattr(audit, "MORNINGS", pd.DatetimeIndex([morning]))
    run, model, labels = tmp_path / "run", tmp_path / "model", tmp_path / "labels.csv"
    run.mkdir()
    model.mkdir()
    frame = pd.DataFrame({
        "cutoff": morning, "deadline": "2018-04-04 00:00:00",
        "order_id": [f"{i:03}" for i in range(101)],
    })
    frame.assign(milestone="Approved", seller_count=1).to_csv(run / "features.csv", index=False)
    frame.head(100).assign(strategy="deadline").to_csv(run / "queue.csv", index=False)
    frame.tail(100).to_csv(model / "model_queue.csv", index=False)
    frame.assign(risk=frame.index / 100, rank=101 - frame.index).to_csv(model / "scores.csv", index=False)
    labels.write_text("order_id,received_at\n001,2018-04-04 00:00:00\n000,2018-04-03 01:00:00\n")
    pd.DataFrame({
        "period": "evaluation", "strategy": ["deadline", "model"], "used_slots": 100,
        "repeat_slots": 0, "known_outcome_slots": [2, 1], "confirmed_late_slots": 1,
        "unique_confirmed_late_orders": 1, "median_first_alert_hours": 39,
    }).to_csv(model / "comparison.csv", index=False)
    (run / "manifest.csv").write_text(
        "fingerprint,capacity,reentry,observation_end\nabc,100,daily,2018-10-31 23:59:59\n")
    (model / "freeze.json").write_text(json.dumps({
        "source": "abc", "simulation": "run", "mode": "train",
        "validation_end": "2018-04-02", "test_end": "2018-07-02",
        "label_hash": hashlib.sha256(labels.read_bytes()).hexdigest(),
        "feature_hash": hashlib.sha256((run / "features.csv").read_bytes()).hexdigest(),
    }))
    return run, model, labels


def test_reconstruction(exports):
    rows = audit.reconstruct(*exports).set_index("order_id")
    assert rows.loc["001", "outcome"] == "late"
    assert rows.loc["000", "outcome"] == "on_time"
    assert rows.loc["100", "outcome"] == "unknown"
    assert rows.loc["100", "model_selected"] and not rows.loc["100", "deadline_selected"]


@pytest.mark.parametrize("file,old,new,error", [
    ("labels.csv", "001", "003", "Frozen input"),
    ("scores.csv", ",101\n", ",102\n", "rank mismatch"),
    ("model_queue.csv", ",001\n", ",000\n", "membership mismatch"),
    ("comparison.csv", ",39\n", ",38\n", "SQL mismatch"),
])
def test_mismatched_exports(exports, file, old, new, error):
    _, model, labels = exports
    path = labels if file == labels.name else model / file
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(ValueError, match=error):
        audit.reconstruct(*exports)


def test_unknown_categories(tmp_path):
    path = tmp_path / "outcomes.csv"
    path.write_text("period,strategy,outcome,slots,unique_orders\n"
                    "evaluation,model,confirmed_late,4,1\n"
                    "evaluation,model,cancelled,5,2\n")
    counts = {"model": {"first": {"unknown": 2}, "repeat": {"unknown": 3}}}
    assert audit.unknown_repeats(path, counts) == {"model": {"cancelled": 3}}
    counts["model"]["repeat"]["unknown"] = 4
    with pytest.raises(ValueError, match="Unknown outcomes"):
        audit.unknown_repeats(path, counts)


def test_validation_maturity_exclusive_boundaries(tmp_path):
    path = tmp_path / "features.csv"
    path.write_text("cutoff,deadline\n2018-01-28,2018-04-02\n2018-01-29,2018-07-02\n"
                    "2018-03-25,2018-04-01\n2018-03-26,2018-07-03\n")
    folds = audit.validation_maturity(path)
    assert [fold["snapshots"] for fold in folds] == [1, 1, 1]
    assert [fold["deadline_at_or_after_april_2"] for fold in folds] == [1, 1, 0]
    assert [fold["deadline_at_or_after_july_2"] for fold in folds] == [0, 1, 0]
