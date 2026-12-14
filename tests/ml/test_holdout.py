import csv
from datetime import date, datetime

import pytest

from scripts.check_holdout import coverage, parse_timestamp


@pytest.fixture
def orders(tmp_path):
    def write(rows):
        path = tmp_path / "orders.csv"
        fields = ["order_id", "order_purchase_timestamp", "order_estimated_delivery_date", "order_delivered_customer_date", "order_status"]
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields)
            writer.writerows(rows)
        return path
    return write


def check(path, **kwargs):
    options = dict(start=date(2018, 7, 2), stop=date(2018, 7, 4), observation_end=datetime(2018, 10, 31, 23, 59, 59), capacity=2, followup_days=30)
    options.update(kwargs)
    return coverage(path, **options)


def test_cutoff_promise_and_status_semantics(orders):
    path = orders([
        ["at-cutoff", "2018-07-02 09:00:00", "2018-07-02 00:00:00", "", "canceled"],
        ["after-cutoff", "2018-07-02 09:00:01", "2018-07-03 00:00:00", "", "unavailable"],
        ["delivered-at-cutoff", "2018-07-01 00:00:00", "2018-07-03 00:00:00", "2018-07-02 09:00:00", "delivered"],
        ["delivered-after-cutoff", "2018-07-01 00:00:00", "2018-07-03 00:00:00", "2018-07-02 09:00:01", "delivered"],
        ["past-promise", "2018-07-01 00:00:00", "2018-07-01 00:00:00", "", "shipped"],
        ["no-purchase", "", "2018-07-03 00:00:00", "", "shipped"],
        ["no-promise", "2018-07-01 00:00:00", "", "", "shipped"],
    ])
    result = check(path)
    assert result["candidate_slots"] == 3
    assert result["distinct_candidates"] == 3
    assert result["days_at_capacity"] == 1
    assert result["weekly"][0]["min_daily_candidates"] == 1
    assert result["weekly"][0]["max_daily_candidates"] == 2


def test_followup_from_exclusive_deadline_and_reentry(orders):
    path = orders([
        ["mature", "2018-07-01 00:00:00", "2018-07-03 00:00:00", "", "created"],
        ["one-day-short", "2018-07-01 00:00:00", "2018-07-04 00:00:00", "", "created"],
    ])
    result = check(path, observation_end=datetime(2018, 8, 3), capacity=1)
    assert result["candidate_slots"] == 4
    assert result["distinct_candidates"] == 2
    assert result["followup_distinct_candidates"] == 1
    assert result["followup_candidate_slots"] == 2
    assert result["followup_days_at_capacity"] == 2
    assert result["weekly"][0]["followup_candidate_slots"] == 2
    assert result["weekly"][0]["minimum_deadline_followup_days"] == 29
    short = check(path, observation_end=datetime(2018, 8, 2, 23, 59, 59), capacity=1)
    assert short["followup_days_at_capacity"] == 0


def test_week_boundaries_empty_mornings_and_no_private_output(orders):
    path = orders([["private-id", "2018-07-08 09:00:00", "2018-07-09 00:00:00", "", "created"]])
    result = check(path, start=date(2018, 7, 8), stop=date(2018, 7, 11))
    assert [w["candidate_slots"] for w in result["weekly"]] == [1, 1]
    assert [w["mornings"] for w in result["weekly"]] == [1, 2]
    assert result["weekly"][1]["min_daily_candidates"] == 0
    assert result["distinct_candidates"] == 1
    assert "private-id" not in str(result)
    assert len(result["source_sha256"]) == 64


@pytest.mark.parametrize("value", ["", "2018-02-30 09:00:00", "2018-07-02T09:00:00", "2018-07-02 09:00:00Z", "2018-07-02 24:00:00"])
def test_timestamp_parsing_matches_staging(value):
    assert parse_timestamp(value) is None


def test_bad_delivery_is_null_like_sql(orders):
    path = orders([["x", "2018-07-01 00:00:00", "2018-07-03 00:00:00", "invalid", "delivered"]])
    assert check(path)["candidate_slots"] == 2


def test_validation(orders):
    path = orders([["duplicate", "", "", "", ""], ["duplicate", "", "", "", ""]])
    with pytest.raises(ValueError, match="unique"):
        check(path)
    for options in ({"stop": date(2018, 7, 2)}, {"capacity": 0}, {"followup_days": -1}, {"observation_end": datetime(2018, 7, 2, 8)}):
        with pytest.raises(ValueError):
            check(path, **options)


def test_empty_source_includes_all_mornings(orders):
    result = check(orders([]))
    assert result["source_rows"] == 0
    assert result["mornings"] == 2
    assert result["candidate_slots"] == result["days_at_capacity"] == 0
    assert result["weekly"][0]["minimum_deadline_followup_days"] is None
