import numpy as np
import pandas as pd
import pytest

from fulfilment.ml.routes import ROUTE_FEATURES, TRANSIT_FEATURES, route_features


def snapshots(rows, *, index=None):
    frame = pd.DataFrame(rows, columns=["cutoff", "order_id", "route", "handed_off"])
    frame["cutoff"] = pd.to_datetime(frame["cutoff"], format="ISO8601")
    frame["hours_since_handoff"] = 15.0
    frame["remaining_hours"] = 2.0
    if index is not None:
        frame.index = index
    return frame


def history(rows):
    dates = ["purchased_at", "handoff_at", "received_at", "deadline"]
    events = pd.DataFrame(rows, columns=["order_id", "route", *dates])
    events[dates] = events[dates].apply(pd.to_datetime, format="ISO8601")
    return events


def test_receipt_cutoffs_and_independent_route_support():
    events = history([
        ("future", "SP>RJ", "2018-01-01", "2018-01-01", "2018-01-03", "2018-01-02"),
        ("market", "MG>RJ", "2018-01-01", "2018-01-01", "2018-01-01 10:00", "2018-01-05"),
        ("current", "SP>RJ", "2018-01-01", "2018-01-01", "2018-01-05", "2018-01-04"),
        ("1", "SP>RJ", "2018-01-01", "2018-01-01", "2018-01-01 20:00", "2018-01-03"),
        ("2", "SP>RJ", "2018-01-01", None, "2018-01-01 20:00", "2018-01-03"),
        ("3", "SP>RJ", "2018-01-01", "2018-01-02", "2018-01-01 20:00", "2018-01-03"),
        ("4", "SP>RJ", "2018-01-01", "2017-12-31", "2018-01-01 20:00", "2018-01-03"),
        ("5", "SP>RJ", "2018-01-01", "2018-01-01 14:00", "2018-01-02", "2018-01-02"),
        ("6", "SP>RJ", "2018-01-01", "2018-01-01 14:00", "2018-01-02", None),
        ("bad", "SP>RJ", "2018-01-03", "2018-01-01", "2018-01-01 20:00", "2018-01-01"),
    ])
    frame = snapshots([
        ("2018-01-02", "current", "SP>RJ", 1),
        ("2018-01-01 23:59:59.999999999", "current", "SP>RJ", 1),
        ("2018-01-02", "unseen", None, 1),
        ("2018-01-02", "pre-handoff", "SP>RJ", 0),
        ("2018-01-02", "sparse", "MG>RJ", 1),
    ], index=pd.Index([8, 2, 5, 2, 9], name="snapshot"))

    features = route_features(frame, events)

    assert features.index.equals(frame.index)
    assert features.columns.tolist() == ROUTE_FEATURES + TRANSIT_FEATURES
    assert np.isfinite(features.to_numpy()).all()
    assert features["route_receipt_count"].tolist() == [6, 4, 0, 6, 1]
    assert features["route_label_count"].tolist() == [5, 4, 0, 5, 1]
    assert features["route_late_uses_route"].tolist() == [1, 0, 0, 1, 0]
    assert features["route_late_rate"].tolist() == pytest.approx([1 / 5, 0, 1 / 6, 1 / 5, 1 / 6])
    assert features["route_transit_count"].tolist() == [3, 1, 0, 3, 1]
    assert features["route_transit_uses_route"].eq(0).all()
    assert features["route_mean_transit_hours"].tolist() == [12.5, 15, 12.5, 12.5, 12.5]
    assert features["route_missing"].tolist() == [0, 0, 1, 0, 0]
    assert features["transit_elapsed_over_mean_hours"].tolist() == [2.5, 0, 2.5, 0, 2.5]
    assert features["transit_slack_hours"].tolist() == [2, 2, 2, 0, 2]

    changed_future = events.copy()
    future = changed_future["order_id"].eq("future")
    changed_future.loc[future, "route"] = "MG>RJ"
    changed_future.loc[future, "deadline"] = pd.Timestamp("2018-01-10")
    changed_future.loc[future, "handoff_at"] = pd.Timestamp("2018-01-02")
    changed_future.loc[future, "received_at"] = pd.Timestamp("2018-01-04")
    pd.testing.assert_frame_equal(features, route_features(frame, changed_future))


def test_duration_can_use_route_without_deadline_support():
    events = history([
        (str(i), "SP>RJ", "2018-01-01", "2018-01-01", "2018-01-02", None)
        for i in range(5)
    ] + [("other", None, "2018-01-01", "2018-01-01", "2018-01-01", None)])
    frame = snapshots([("2018-01-02", "future", "SP>RJ", 1)])

    feature = route_features(frame, events).iloc[0]

    assert feature["route_late_available"] == feature["route_late_rate"] == 0
    assert feature["route_transit_uses_route"] == feature["route_transit_available"] == 1
    assert feature["route_mean_transit_hours"] == 24
    assert feature["transit_elapsed_over_mean_hours"] == -9
    assert feature["transit_slack_hours"] == -7


@pytest.mark.parametrize("event_rows", [
    [],
    [("candidate", "SP>RJ", "2018-01-01", "2018-01-01", "2018-01-02", "2018-01-01")],
])
def test_no_visible_history_and_empty_snapshots(event_rows):
    frame = snapshots([("2018-01-01", "candidate", None, 1)])
    events = history(event_rows)

    features = route_features(frame, events)

    assert features["route_missing"].eq(1).all()
    assert features.drop(columns="route_missing").eq(0).all().all()
    assert route_features(frame.iloc[:0], events).shape == (0, len(ROUTE_FEATURES + TRANSIT_FEATURES))


def test_received_order_cannot_supply_its_own_route_history():
    frame = snapshots([("2018-01-02", "candidate", "SP>RJ", 1)])
    events = history([("candidate", "SP>RJ", "2018-01-01", None, "2018-01-02", "2018-01-02")])

    with pytest.raises(ValueError, match="eligible snapshot at or after its receipt"):
        route_features(frame, events)
