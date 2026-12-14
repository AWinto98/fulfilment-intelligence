import pandas as pd
import pytest

from fulfilment.ml.data import FEATURES
from fulfilment.ml.snapshots import build_snapshots


_ORDER_COLUMNS = [
    "order_id", "order_purchase_timestamp", "order_estimated_delivery_date",
    "order_approved_at", "order_delivered_carrier_date", "order_delivered_customer_date",
    "order_status",
]


def _write(raw, orders, items=()):
    rows = [dict(zip(_ORDER_COLUMNS, row)) for row in orders]
    pd.DataFrame(rows, columns=_ORDER_COLUMNS).to_csv(
        raw / "olist_orders_dataset.csv", index=False,
    )
    pd.DataFrame(items, columns=["order_id", "order_item_id", "seller_id"]).to_csv(
        raw / "olist_order_items_dataset.csv", index=False,
    )


def test_snapshot_times_and_milestone_visibility(tmp_path):
    _write(tmp_path, [
        ("001", "2018-01-03 09:00:00", "2018-01-04 15:00:00",
         "2018-01-03 09:00:00", "2018-01-03 10:00:00", "2018-01-04 09:00:00"),
        ("002", "2018-01-03 09:00:01", "2018-01-04 00:00:00",
         "2018-01-03 08:00:00", "", "", "canceled"),
        ("NA", "2018-01-02 09:00:00", "2018-01-05 00:00:00",
         "2018-01-04 09:00:01", "2018-01-03 09:00:00"),
        ("closed", "2018-01-02 09:00:00", "2018-01-04 00:00:00",
         "", "", "2018-01-03 09:00:00"),
        ("expired", "2018-01-02 09:00:00", "2018-01-02 00:00:00"),
        ("invalid-estimate", "2018-01-02 09:00:00", "2018-01-05T00:00:00"),
        ("unknown-purchase", "", "2018-01-05 00:00:00"),
    ])
    actual = build_snapshots(tmp_path, pd.Timestamp("2018-01-03"), pd.Timestamp("2018-01-06"))
    assert actual.columns.tolist() == ["cutoff", "order_id", "deadline", *FEATURES]
    assert actual[FEATURES].dtypes.eq("float64").all()
    assert list(zip(actual["cutoff"].dt.day, actual["order_id"])) == [
        (3, "001"), (3, "NA"), (4, "002"), (4, "NA"), (5, "NA"),
    ]
    assert actual["deadline"].eq(actual["deadline"].dt.normalize()).all()
    assert actual["remaining_hours"].tolist() == [39, 63, 15, 39, 15]
    assert actual["age_hours"].tolist() == pytest.approx([0, 24, 24 - 1 / 3600, 48, 72])
    assert actual["approved"].tolist() == [1, 0, 1, 0, 1]
    assert actual["handed_off"].tolist() == [0, 1, 0, 1, 1]
    assert actual["hours_since_approval"].tolist() == pytest.approx([0, 0, 25, 0, 24 - 1 / 3600])
    assert actual["hours_since_handoff"].tolist() == [0, 0, 0, 24, 48]
    assert actual["ambiguous"].tolist() == [0, 1, 1, 1, 1]
    assert actual[["seller_count", "seller_n", "seller_rate_delta"]].eq(0).all().all()
    one_day = build_snapshots(tmp_path, pd.Timestamp("2018-01-04"), pd.Timestamp("2018-01-05"))
    pd.testing.assert_frame_equal(one_day, actual.loc[actual["cutoff"].dt.day.eq(4)].reset_index(drop=True))


def test_seller_history_is_point_in_time_and_deduplicated(tmp_path):
    orders, items = [], []
    for seller, count, late_count in [("a", 20, 10), ("b", 22, 11), ("c", 20, 15), ("d", 19, 19)]:
        for i in range(count):
            order = f"{seller}-{i}"
            promised = "2018-01-02 00:00:00" if i < late_count else "2018-01-04 00:00:00"
            received = "2018-01-03 09:00:00" if i == 0 else "2018-01-03 00:00:00"
            orders.append((order, "2018-01-01 00:00:00", promised, "", "", received))
            items.extend([(order, 1, seller), (order, 2, seller)])
    # One historical multi-seller receipt counts once globally and once for each seller.
    orders.append(("shared", "2018-01-01 00:00:00", "2018-01-02 00:00:00", "", "", "2018-01-03 00:00:00"))
    items.extend([("shared", 1, "other"), ("shared", 2, "d")])
    orders.extend([
        ("bad-receipt", "2018-01-01 00:00:00", "2018-01-04 00:00:00", "", "", "2017-12-01 00:00:00"),
        ("missing-promise", "2018-01-01 00:00:00", "", "", "", "2018-01-03 09:00:00"),
        ("future", "2018-01-01 00:00:00", "2018-01-02 00:00:00", "", "", "2018-01-03 09:00:01"),
    ])
    items.extend([(order, 1, "a") for order in ["bad-receipt", "missing-promise", "future"]])
    for order, linked_sellers in {
        "ties": ["a", "b"], "highest": ["a", "c"], "full": ["d"],
        "sparse": ["other", "unknown"], "no-seller": ["", "   "],
    }.items():
        orders.append((order, "2018-01-03 09:00:00", "2018-01-04 00:00:00"))
        items.extend((order, i + 1, seller) for i, seller in enumerate(linked_sellers))
    _write(tmp_path, orders, items)
    actual = build_snapshots(tmp_path, pd.Timestamp("2018-01-03"), pd.Timestamp("2018-01-04"))
    actual = actual.set_index("order_id")
    assert set(actual.index) == {"ties", "highest", "full", "sparse", "no-seller"}
    assert actual["seller_n"].to_dict() == {"ties": 22, "highest": 20, "full": 20, "sparse": 1, "no-seller": 0}
    assert actual["seller_count"].to_dict() == {"ties": 2, "highest": 2, "full": 1, "sparse": 2, "no-seller": 0}
    market = 56 / 82
    assert actual["seller_rate_delta"].to_dict() == pytest.approx({
        "ties": 0.5 - market, "highest": 0.75 - market, "full": 1 - market,
        "sparse": 0, "no-seller": 0,
    })


def test_empty_intervals_return_feature_schema(tmp_path):
    _write(tmp_path, [("open", "2018-01-01 00:00:00", "2018-01-02 00:00:00")])
    for start, stop in [("2018-01-01", "2018-01-01"), ("2018-01-03", "2018-01-04")]:
        actual = build_snapshots(tmp_path, pd.Timestamp(start), pd.Timestamp(stop))
        assert actual.empty
        assert actual.columns.tolist() == ["cutoff", "order_id", "deadline", *FEATURES]
        assert actual[FEATURES].dtypes.eq("float64").all()
