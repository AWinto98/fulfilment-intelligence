import numpy as np
import pandas as pd
import pytest

from fulfilment.ml.benchmark import metrics, select, blends


def test_metrics_unused_unknown_and_rank_discount():
    day = pd.Timestamp("2018-01-01")
    q = pd.DataFrame({"cutoff": day, "order_id": ["a", "b"], "rank": [1, 2],
                      "deadline": day + pd.Timedelta(days=2)})
    ideal = pd.DataFrame({"late": [2], "dcg": [1 + 1 / np.log2(3)]}, index=[day])
    result = metrics(q, pd.Series({"b": 1}), pd.Series(dtype=float), ideal, 1)
    assert result["unused"] == 98 and result["unknown_slots"] == 1
    assert result["precision_100"] == .01 and result["recall_100"] == .5
    assert result["ndcg_100"] == pytest.approx(1 / (1 + np.log2(3)))


def test_selection_and_floor():
    rows = pd.DataFrame([
        ("deadline_first", "daily", 10, 39, 8),
        ("deadline_first", "once", 11, 39, 0),
        ("xgb_rank", "daily", 12, 15, 3),
        ("hybrid", "reserve", 11, 39, 2),
    ], columns=["strategy", "policy", "unique_late", "median_hours", "repeats"])
    choice = select(rows)
    assert choice["deadline"]["policy"] == "once"
    assert choice["challenger"]["strategy"] == "hybrid"
    assert not select(rows.iloc[:3])["challenger"]["meets_warning_floor"]


def test_ensemble_is_within_morning():
    frame = pd.DataFrame({"cutoff": [1, 1, 2], "remaining_hours": [15, 39, 15]})
    scores = {name: np.array([.2, .6, .1]) for name in ["base", "xgb_rank", "lambda_rank"]}
    result = blends(frame, scores)
    assert result["ensemble"].tolist() == [.5, 1, 1]
    assert result["hybrid"][0] > result["hybrid"][1]


def test_locked_subset_and_unseen_without_backfill():
    from fulfilment.ml.benchmark import compare
    n = 105
    day = pd.Timestamp("2018-01-01 09:00")
    frame = pd.DataFrame({
        "order_id": [str(i).zfill(3) for i in range(n)] * 2,
        "cutoff": [day] * n + [day + pd.Timedelta(days=1)] * n,
        "deadline": day + pd.Timedelta(days=4), "approved": 1, "handed_off": 1,
        "age_hours": 10, "hours_since_approval": 1, "remaining_hours": 90,
        "seller_n": 0, "seller_rate_delta": 0.,
    })
    labels = pd.Series({"000": 1, "104": 1})
    rows, weeks, unseen = compare(frame, {"score": np.tile(np.arange(n), 2)},
                                  labels, ["104"], {"daily", "once"})
    assert set(rows.policy) == {"daily", "once"}
    assert rows.query("policy == 'once'").unused.eq(95).all()
    assert weeks.query("policy == 'once'").first_late.eq(2).all()
    assert unseen.query("strategy == 'deadline_first' and policy == 'daily'").used.item() == 0
    assert unseen.query("strategy == 'score' and policy == 'daily'").used.item() == 2
    model = rows.query("strategy == 'score' and policy == 'once'").iloc[0]
    assert model.same_policy_shared == 2 and model.shared == 1


def test_changed_file_fails_closed(tmp_path):
    from fulfilment.ml.experiment import check_files, digest
    path = tmp_path / "candidate"
    path.write_bytes(b"frozen")
    files = {path: digest(path)}
    check_files(files)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        check_files(files)
