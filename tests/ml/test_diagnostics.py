import json

import pandas as pd
import pytest

from fulfilment.ml.diagnostics import diagnose


@pytest.fixture
def candidates():
    rows = [
        ("01", 1, "late", "Purchased", 1, False, False),
        ("01", 2, "late", "Carrier handoff", 2, True, False),
        ("01", 3, "late", "Carrier handoff", 2, True, False),
        ("02", 1, "late", "Approved", 1, False, True),
        ("02", 2, "late", "Carrier handoff", 2, False, True),
        ("03", 1, "late", "Approved", 1, False, True),
        ("03", 2, "late", "Approved", 1, False, False),
        ("03", 3, "late", "Carrier handoff", 1, True, True),
        ("04", 1, "late", "Purchased", 1, True, False),
        ("04", 2, "late", "Approved", 1, False, True),
        ("05", 1, "late", "Approved", 1, True, True),
        ("06", 1, "late", "Purchased", 1, False, False),
        ("06", 2, "late", "Approved", 1, False, False),
        ("07", 1, "unknown", "Purchased", 1, True, False),
        ("07", 2, "unknown", "Purchased", 1, True, True),
        ("08", 1, "on_time", "Approved", 1, True, True),
        ("08", 2, "on_time", "Approved", 1, False, True),
    ]
    frame = pd.DataFrame(rows, columns=["order_id", "day", "outcome", "milestone",
                                       "seller_count", "deadline_selected", "model_selected"])
    frame["cutoff"] = pd.Timestamp("2018-01-01 09:00") + pd.to_timedelta(frame.pop("day") - 1, unit="D")
    frame["deadline"] = pd.Timestamp("2018-01-04")
    return frame.sample(frac=1, random_state=1729)


def test_compares_distinct_late_orders_first_alerts_and_all_slots(candidates):
    result = diagnose(candidates)
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert result["late_order_overlap"] == {"both": 3, "deadline_only": 1, "model_only": 1, "neither": 1}
    assert result["paired_warning_hours"] == {
        "count": 3, "model_earlier": 1, "same_time": 1, "deadline_earlier": 1,
        "median_model_minus_deadline_hours": 0,
    }
    assert result["median_first_late_warning_hours"] == {"deadline": 51, "model": 63}
    assert result["exclusive_late_profiles"] == {
        "deadline_only": {"first_alert_milestones": {"Carrier handoff": 1}, "multi_seller": 1},
        "model_only": {"first_alert_milestones": {"Approved": 1}, "multi_seller": 0},
    }
    assert result["slots"] == {
        "deadline": {"first": {"late": 4, "on_time": 1, "unknown": 1},
                     "repeat": {"late": 1, "on_time": 0, "unknown": 1}},
        "model": {"first": {"late": 4, "on_time": 1, "unknown": 1},
                  "repeat": {"late": 2, "on_time": 1, "unknown": 0}},
    }


def test_changed_selection_dates_change_first_alert_comparisons(candidates):
    order = candidates["order_id"]
    day = candidates["cutoff"].dt.day
    candidates.loc[order.eq("03"), "model_selected"] = day.ge(2)
    candidates.loc[order.eq("04"), "model_selected"] = False
    candidates.loc[order.eq("01") & day.eq(1), "deadline_selected"] = True

    result = diagnose(candidates)
    assert result["late_order_overlap"] == {"both": 2, "deadline_only": 2, "model_only": 1, "neither": 1}
    assert result["paired_warning_hours"] == {
        "count": 2, "model_earlier": 1, "same_time": 1, "deadline_earlier": 0,
        "median_model_minus_deadline_hours": 12,
    }
    assert result["exclusive_late_profiles"]["deadline_only"] == {
        "first_alert_milestones": {"Purchased": 2}, "multi_seller": 0,
    }
    assert result["slots"]["deadline"]["repeat"]["late"] == 2


def test_no_first_alerts(candidates):
    candidates = candidates.assign(deadline_selected=False, model_selected=False)
    result = diagnose(candidates)
    assert result["late_order_overlap"] == {"both": 0, "deadline_only": 0, "model_only": 0, "neither": 6}
    assert result["paired_warning_hours"]["median_model_minus_deadline_hours"] is None
    assert result["median_first_late_warning_hours"] == {"deadline": None, "model": None}


@pytest.mark.parametrize(("column", "value"), [("outcome", "unknown"), ("deadline", pd.Timestamp("2018-01-05"))])
def test_rejects_inconsistent_order_attributes(candidates, column, value):
    first = candidates.loc[candidates["order_id"].eq("01")].index[0]
    candidates.loc[first, column] = value
    with pytest.raises(ValueError, match="Inconsistent outcome or deadline"):
        diagnose(candidates)


def test_rejects_duplicate_candidates(candidates):
    with pytest.raises(ValueError, match="Duplicate candidate"):
        diagnose(pd.concat([candidates, candidates.iloc[[0]]]))
