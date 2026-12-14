import pandas as pd
import pytest

from fulfilment.ml import rolling as r


def test_exclusive_boundary_and_contradictions():
    start, later = r.FOLDS[:2]
    orders = pd.DataFrame({
        "order_id": ["001", "002", "003", "004", "005"],
        "purchased_at": start - pd.Timedelta(days=2),
        "received_at": [start, start - r.SPAN, start - pd.Timedelta(days=1), pd.NaT,
                        start - pd.Timedelta(hours=1)],
        "deadline": start - pd.Timedelta(days=1),
        "handoff_at": [pd.NaT, pd.NaT, start, pd.NaT, start - pd.Timedelta(minutes=5)],
    })
    labels = r.labels_at(orders, [start, later])
    assert labels[start].to_dict() == {"003": 1}
    assert labels[later].to_dict() == {"001": 1}


def test_split_keeps_full_mornings_and_excludes_unlabelled():
    start = r.FOLDS[0]
    mornings = pd.date_range(start, periods=28) + pd.Timedelta(hours=9)
    frame = pd.DataFrame({"cutoff": [start - r.SPAN] * 2 + list(mornings.repeat(100)),
                          "order_id": ["fit", "unknown"] + list(map(str, range(100))) * 28})
    train, y, val = r.split(frame, pd.Series({"fit": 0}), start)
    assert train.order_id.tolist() == ["fit"] and y.tolist() == [0]
    assert len(val) == 2800
    with pytest.raises(ValueError, match="capacity"):
        r.split(frame.iloc[:-1], pd.Series({"fit": 0}), start)
    frame.loc[0, "order_id"] = "0"
    with pytest.raises(ValueError, match="future candidates"):
        r.split(frame, pd.Series({"0": 1}), start)


def test_pooled_repeat_and_paired_warning():
    start = r.FOLDS[0]
    scores = pd.DataFrame({"order_id": [f"{i:03}" for i in range(101)] * 2,
                           "deadline": start + r.SPAN * 2,
                           "cutoff": [start] * 101 + [start + r.SPAN] * 101,
                           "model": [0] + [1] * 100 + [1] * 101})
    result = r.compare(scores, pd.Series({"000": 1, "001": 0}), ["model"])
    assert result["deadline_first"]["repeats"] == 100
    model = result["model"]
    assert model["unique_late"] == 1 and model["late_slots"] == 1
    assert model["repeats"] == 99 and model["unknown_slots"] == 197
    assert model["later"] == 1 and model["paired_median_hours"] == -672


def test_event_cap_and_deadline(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("order_id,order_purchase_timestamp,order_delivered_carrier_date,"
                    "order_delivered_customer_date,order_estimated_delivery_date\n"
                    "01,2018-01-01,2018-07-02,2018-07-03,2018-01-02\n"
                    "02,2018-03-26,2018-03-26,2018-03-27,2018-04-01\n")
    events = r.load_events(path)
    assert events.order_id.tolist() == ["01"]
    assert events[["received_at", "handoff_at"]].isna().all().all()
    assert events.deadline.iloc[0] == pd.Timestamp("2018-01-03")


def test_sql_membership_and_order(tmp_path):
    queue = pd.DataFrame({"order_id": ["01", "02"], "cutoff": r.VALIDATION_START,
                          "deadline": r.VALIDATION_START + r.SPAN})
    export = tmp_path / "queue.csv"
    queue.assign(strategy="deadline", rank=[1, 2]).to_csv(export, index=False)
    r.verify_baseline(queue, export)
    queue.assign(strategy="deadline", rank=[2, 1]).to_csv(export, index=False)
    with pytest.raises(ValueError, match="PostgreSQL"):
        r.verify_baseline(queue, export)
