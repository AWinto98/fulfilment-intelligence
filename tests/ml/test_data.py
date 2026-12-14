import numpy as np
import pandas as pd
import pytest

from fulfilment.ml.data import FEATURES, load, matrix, read_features


def snapshot(order_id, cutoff, **fields):
    return {
        "cutoff": cutoff,
        "order_id": order_id,
        "deadline": "2018-11-01 00:00:00",
        "age_hours": 24,
        "remaining_hours": 72,
        "approved_at": "",
        "handoff_at": "",
        "milestone": "Purchased",
        "ambiguous": "f",
        "seller_count": 1,
        "seller_rate": 0.10,
        "market_rate": 0.10,
        "seller_n": 0,
        "seller_id": "unseen-seller",
        **fields,
    }


def export(tmp_path, rows, receipts=()):
    features = tmp_path / "features.csv"
    labels = tmp_path / "labels.csv"
    pd.DataFrame(rows).to_csv(features, index=False)
    pd.DataFrame(receipts, columns=["order_id", "received_at"]).to_csv(labels, index=False)
    return features, labels


def test_partitions_keep_unknown_rows_and_purge_overlapping_ids(tmp_path):
    rows = [
        snapshot("001", "2017-12-29 09:00", deadline="2017-12-31"),
        snapshot("001", "2017-12-30 09:00", deadline="2017-12-31"),
        snapshot("train-boundary", "2017-12-30 09:00"),
        snapshot("train-val", "2017-12-30 09:00"),
        snapshot("train-val", "2018-01-01 09:00"),
        snapshot("all-splits", "2017-12-30 09:00"),
        snapshot("all-splits", "2018-01-01 09:00"),
        snapshot("all-splits", "2018-04-02 09:00"),
        snapshot("val-end", "2018-04-01 09:00"),
        snapshot("val-boundary", "2018-04-01 09:00"),
        snapshot("oct31", "2018-07-01 09:00"),
        snapshot("nov01", "2018-07-01 09:00"),
        snapshot("after-test", "2018-07-02 09:00"),
    ]
    receipts = [
        ("001", "2017-12-31 00:00:00"),
        ("train-boundary", "2018-01-01 00:00:00"),
        ("val-end", "2018-04-01 23:59:59"),
        ("val-boundary", "2018-04-02 00:00:00"),
        ("oct31", "2018-10-31 23:59:59"),
        ("nov01", "2018-11-01 00:00:00"),
    ]
    _, labels = export(tmp_path, rows, receipts)

    train, val, test, stats = load(tmp_path, labels)

    assert train["order_id"].tolist() == ["001", "001"]
    assert train["target"].tolist() == [1, 1]
    assert val["order_id"].tolist() == ["train-val", "val-boundary", "val-end"]
    assert val["target"].isna().tolist() == [True, True, False]
    assert val["target"].iloc[-1] == 0
    assert test["order_id"].tolist() == ["all-splits", "nov01", "oct31"]
    assert test["target"].isna().tolist() == [True, True, False]
    assert test["target"].iloc[-1] == 0
    assert stats["train"] == {
        "eligible_rows": 5,
        "purged_rows": 2,
        "unavailable_labels": 1,
        "rows": 2,
        "orders": 1,
        "repeated_snapshots": 1,
        "labelled_rows": 2,
        "late_rows": 2,
        "on_time_rows": 0,
    }
    assert stats["validation"]["purged_rows"] == 1
    assert stats["test"]["unavailable_labels"] == 2
    assert stats["outside_window_rows"] == 1


def test_cutoff_visible_predictors_and_empty_matrix(tmp_path):
    rows = [
        snapshot("a", "2018-04-02 09:00", approved_at="2018-04-02 09:00"),
        snapshot(
            "b", "2018-04-02 09:00", handoff_at="2018-04-01 09:00",
            ambiguous="t", seller_n=42, seller_rate=0.25,
        ),
    ]
    path, labels = export(tmp_path, rows)

    features = read_features(path)
    predictors = matrix(features)

    assert predictors.columns.tolist() == FEATURES
    assert predictors["approved"].tolist() == [1, 0]
    assert predictors["handed_off"].tolist() == [0, 1]
    assert predictors["hours_since_approval"].tolist() == [0, 0]
    assert predictors["hours_since_handoff"].tolist() == [0, 24]
    assert predictors["seller_n"].tolist() == [0, 42]
    assert predictors["seller_rate_delta"].tolist() == pytest.approx([0, 0.15])
    assert predictors["ambiguous"].tolist() == [0, 1]
    assert np.isfinite(predictors.to_numpy()).all()
    train, val, test, _ = load(tmp_path, labels)
    assert matrix(train).shape == matrix(val).shape == (0, len(FEATURES))
    assert test["target"].isna().all()


@pytest.mark.parametrize("column", ["received_at", "rank", "order_status", "seller_id"])
def test_matrix_rejects_columns_outside_allowlist(column):
    frame = pd.DataFrame(0, index=[0], columns=[*FEATURES, column])
    with pytest.raises(ValueError, match="forbidden columns"):
        matrix(frame)


def test_matrix_rejects_duplicate_and_nonfinite_predictors():
    frame = pd.DataFrame(0.0, index=[0], columns=[*FEATURES, FEATURES[0]])
    with pytest.raises(ValueError, match="duplicate columns"):
        matrix(frame)
    frame = pd.DataFrame(np.inf, index=[0], columns=FEATURES)
    with pytest.raises(ValueError, match="predictors must be finite"):
        matrix(frame)


def test_export_rejects_duplicate_keys_and_headers(tmp_path):
    row = snapshot("a", "2018-04-02 09:00")
    path, labels = export(tmp_path, [row, row])
    with pytest.raises(ValueError, match="duplicate snapshot key"):
        load(tmp_path, labels)

    path, labels = export(tmp_path, [row], [("a", "2018-04-03")] * 2)
    with pytest.raises(ValueError, match="duplicate order_id in labels"):
        load(tmp_path, labels)

    header, body = path.read_text().splitlines()
    path.write_text(f"{header},order_id\n{body},a\n")
    with pytest.raises(ValueError, match="duplicate columns"):
        read_features(path)


def test_rejects_future_milestones_and_ineligible_received_orders(tmp_path):
    row = snapshot("a", "2018-04-02 09:00", approved_at="2018-04-02 09:00:01")
    path, _ = export(tmp_path, [row])
    with pytest.raises(ValueError, match="approved_at follows snapshot cutoff"):
        read_features(path)

    _, labels = export(tmp_path, [dict(row, approved_at="")], [("a", "2018-04-02 09:00")])
    with pytest.raises(ValueError, match="eligible snapshot at or after its receipt"):
        load(tmp_path, labels)
