import numpy as np
import pandas as pd
import pytest

from fulfilment.ml.policies import POLICIES, replay


def candidates(days=6, orders=("001", "002", "003")):
    frame = pd.DataFrame([
        {"cutoff": pd.Timestamp("2018-01-27 09:00") + pd.Timedelta(days=day),
         "order_id": order, "deadline": pd.Timestamp("2018-03-01"),
         "milestone": "placed", "risk": float(len(orders) - index),
         "outcome": "private evaluation value"}
        for day in range(days) for index, order in enumerate(orders)
    ])
    return frame


def selected_days(queue, order="001"):
    return queue.loc[queue.order_id == order, "cutoff"].dt.day.tolist()


def test_daily_order_ties_original_columns_and_input_unchanged():
    frame = candidates(days=2)
    frame["risk"] = 1.0
    frame.loc[frame.order_id == "003", "deadline"] -= pd.Timedelta(days=1)
    frame = frame.sample(frac=1, random_state=9)
    original = frame.copy(deep=True)
    result = replay(frame, capacity=2)
    assert tuple(result) == POLICIES
    assert result["daily"].order_id.tolist() == ["003", "001"] * 2
    assert result["daily"]["rank"].tolist() == [1, 2] * 2
    assert set(result["daily"].columns) == set(frame.columns) | {"rank"}
    pd.testing.assert_frame_equal(frame, original)


def test_cooldowns_skip_full_mornings_and_persist_across_month_boundary():
    result = replay(candidates(), capacity=1)
    assert selected_days(result["daily"]) == [27, 28, 29, 30, 31, 1]
    assert selected_days(result["skip_one"]) == [27, 29, 31]
    assert selected_days(result["skip_two"]) == [27, 30]
    assert result["skip_one"].order_id.tolist() == ["001", "002"] * 3
    assert result["skip_two"].order_id.tolist() == ["001", "002", "003"] * 2


def test_missing_mornings_do_not_extend_calendar_cooldown():
    frame = candidates(days=4, orders=("001",))
    frame = frame.iloc[[0, 3]]
    result = replay(frame, capacity=1)
    assert len(result["skip_one"]) == len(result["skip_two"]) == 2


def test_milestone_compares_with_last_selection_including_reversion():
    frame = candidates(days=5, orders=("001",))
    frame["milestone"] = ["placed", "placed", "handoff", "handoff", "placed"]
    result = replay(frame, capacity=1)
    assert selected_days(result["milestone"]) == [27, 29, 31]
    assert result["once"].order_id.tolist() == ["001"]


def test_unselected_milestone_does_not_update_history():
    frame = candidates(days=4, orders=("001", "002"))
    # 002 is selected day 2, changes while outranked on day 3, then stays changed.
    frame.loc[(frame.cutoff.dt.day == 28) & (frame.order_id == "002"), "risk"] = 9
    frame.loc[(frame.cutoff.dt.day >= 29) & (frame.order_id == "002"), "milestone"] = "handoff"
    frame.loc[(frame.cutoff.dt.day >= 29) & (frame.order_id == "001"), "milestone"] = "handoff"
    assert replay(frame, 1)["milestone"].order_id.tolist() == ["001", "002", "001", "002"]


def test_reserve_guarantees_new_alerts_and_retains_ranking():
    frame = candidates(days=3, orders=tuple(f"{i:03}" for i in range(8)))
    queue = replay(frame, capacity=4)["reserve"]
    groups = [g.order_id.tolist() for _, g in queue.groupby("cutoff")]
    assert groups == [["000", "001", "002", "003"],
                      ["000", "001", "002", "004"],
                      ["000", "001", "002", "005"]]


def test_reserve_ceil_quota_and_backfill_when_new_alerts_scarce():
    frame = candidates(days=3, orders=tuple(f"{i:03}" for i in range(6)))
    queue = replay(frame, capacity=5)["reserve"]
    groups = [g.order_id.tolist() for _, g in queue.groupby("cutoff")]
    assert groups == [["000", "001", "002", "003", "004"],
                      ["000", "001", "002", "003", "005"],
                      ["000", "001", "002", "003", "004"]]
    frame = candidates(days=2, orders=tuple(f"{i:03}" for i in range(10)))
    queue = replay(frame, capacity=5)["reserve"]
    assert queue.iloc[5:].order_id.tolist() == ["000", "001", "002", "005", "006"]


def test_underfilled_empty_and_once_no_repeats():
    frame = candidates(days=4, orders=("001",))
    result = replay(frame, capacity=100)
    assert len(result["daily"]) == len(result["reserve"]) == 4
    assert len(result["once"]) == len(result["milestone"]) == 1
    assert len(result["skip_one"]) == len(result["skip_two"]) == 2
    empty = replay(frame.iloc[:0])
    assert all(queue.empty and queue["rank"].dtype == "int64" for queue in empty.values())
    for queue in result.values():
        assert not queue.duplicated(["cutoff", "order_id"]).any()
        assert queue["rank"].eq(1).all()


@pytest.mark.parametrize("capacity", [0, -1, 1.5, True, "100", None])
def test_invalid_capacity(capacity):
    with pytest.raises(ValueError, match="capacity"):
        replay(candidates(), capacity)


@pytest.mark.parametrize("column,value", [
    ("risk", np.nan), ("risk", np.inf), ("risk", -np.inf),
    ("cutoff", pd.NaT), ("deadline", pd.NaT),
    ("order_id", None), ("milestone", None),
])
def test_invalid_values(column, value):
    frame = candidates()
    frame.loc[0, column] = value
    with pytest.raises(ValueError, match=column):
        replay(frame)


def test_reject_duplicate_and_missing_columns_and_nonstring_ids():
    frame = candidates()
    with pytest.raises(ValueError, match="duplicate snapshot"):
        replay(pd.concat([frame, frame.iloc[[0]]]))
    with pytest.raises(ValueError, match="missing replay columns"):
        replay(frame.drop(columns="risk"))
    with pytest.raises(ValueError, match="order_id"):
        replay(frame.assign(order_id=1))
    with pytest.raises(ValueError, match="risk"):
        replay(frame.assign(risk="1"))
    with pytest.raises(ValueError, match="cutoff"):
        replay(frame.assign(cutoff="2018-01-27"))


def test_outcomes_do_not_affect_membership():
    frame = candidates()
    before = replay(frame, capacity=2)
    frame["outcome"] = np.arange(len(frame))
    after = replay(frame, capacity=2)
    for name in POLICIES:
        pd.testing.assert_frame_equal(before[name].drop(columns="outcome"),
                                      after[name].drop(columns="outcome"))
