from datetime import date, datetime, timedelta

import pytest

from fulfilment.ai.trend import compare
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Missing, Service

PINNED = Selection(run_id="demo", cutoff=datetime(2018, 5, 1, 9), strategy="milestone", capacity=1)
EARLIER = date(2018, 4, 29)


@pytest.fixture
def service(tmp_path):
    def populate(db):
        demo(db)
        cutoff = "2018-04-29 09:00:00"
        db.execute("INSERT INTO mornings VALUES ('demo','2018-04-28 09:00:00',0)")
        db.execute("INSERT INTO mornings VALUES ('demo',?,13)", (cutoff,))
        db.execute("UPDATE candidates SET seller_count=2 WHERE order_id='order-061'")
        for rank, i in enumerate([*range(1, 4), *range(61, 71)], start=1):
            key = f"order-{i:03}"
            supported = i > 60
            db.execute("INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                "demo", cutoff, key, "2018-05-04 00:00:00", 48, 111, "2018-04-28 09:00:00",
                None, "Approved", False, 2 if i == 61 else 1, "seller-a" if supported else "seller-b",
                20 if supported else 2, .05 if supported else .07, .07,
                ("Multiple sellers with order-level milestones; manual review" if i == 61 else
                 "Approved with no recorded carrier handoff; seller follow-up"),
            ))
            db.executemany("INSERT INTO rankings VALUES (?,?,?,?,?,?,?)", [
                ("demo", cutoff, strategy, rank, key, 0, "Synthetic rank.")
                for strategy in ("deadline", "milestone")
            ])

    path = tmp_path / "trend.sqlite"
    build_sqlite(path, populate)
    return Service(Database(path))


def texts(facts):
    result = {fact.id: fact.text for fact in facts}
    assert len(result) == len(facts)
    return result


def test_compares_cumulative_history_and_distinct_eligible_orders(service):
    result = texts(compare(service, PINNED, "seller-a", EARLIER))
    assert "2018-04-29 09:00:00" in result["trend.earlier"]
    assert "10 of 13 distinct eligible orders" in result["trend.earlier"]
    assert "20 cumulative observed deliveries" in result["trend.earlier"]
    assert "5.00%" in result["trend.earlier"]
    assert "2018-05-01 09:00:00" in result["trend.current"]
    assert "60 of 120 distinct eligible orders" in result["trend.current"]
    assert "30 cumulative observed deliveries" in result["trend.current"]
    assert "10.00%" in result["trend.current"]
    assert "+50" in result["trend.workload"]
    assert "+5.00 percentage points" in result["trend.late_share"]
    assert "exclude deliveries still unobserved at each cutoff" in result["trend.limitations"]
    assert "leave causes and eventual outcomes unknown" in result["trend.limitations"]
    assert "trend.incomplete" not in result
    wire = str(result)
    assert all(token not in wire for token in ("demo", "seller-a", "order-061", "Synthetic rank"))


def test_sparse_samples_keep_workload_and_do_not_substitute_market_share(service):
    result = texts(compare(service, PINNED, "seller-b", EARLIER))
    assert "2 cumulative observed deliveries" in result["trend.earlier"]
    assert "4 cumulative observed deliveries" in result["trend.current"]
    assert "fewer than 20" in result["trend.current"]
    assert "+57" in result["trend.workload"]
    assert "trend.incomplete" in result
    assert "trend.late_share" not in result
    assert "%" not in str(result)


@pytest.mark.parametrize("earlier", [date(2018, 5, 1), date(2018, 5, 2), PINNED.cutoff.date() - timedelta(days=367)])
def test_rejects_dates_outside_bound(service, earlier):
    with pytest.raises(ValueError, match="1 to 366 days"):
        compare(service, PINNED, "seller-a", earlier)


def test_accepts_366_days_and_reports_missing_morning(service):
    result = texts(compare(service, PINNED, "seller-a", PINNED.cutoff.date() - timedelta(days=366)))
    assert "earlier morning" in result["trend.incomplete"]
    assert "60 of 120" in result["trend.current"]
    assert "trend.earlier" not in result
    assert "trend.workload" not in result


def test_missing_seller_at_earlier_morning_is_partial(service):
    result = texts(compare(service, PINNED, "seller-a", date(2018, 4, 28)))
    assert "no eligible orders represented" in result["trend.incomplete"]
    assert "2018-05-01 09:00:00" in result["trend.current"]
    assert "trend.late_share" not in result


def test_missing_pinned_seller_propagates(service):
    with pytest.raises(Missing, match="^seller$"):
        compare(service, PINNED, "absent-seller", EARLIER)
