import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fulfilment.ml.geography import geography


def write(raw, name, rows, columns):
    pd.DataFrame(rows, columns=columns).to_csv(raw / f"olist_{name}_dataset.csv", index=False)


@pytest.fixture
def raw(tmp_path):
    write(tmp_path, "orders", [
        ("001", "c1"), ("multi", "c1"), ("missing-seller", "c1"),
        ("missing-coords", "c2"), ("missing-state", "c3"),
        ("same", "c4"), ("no-items", "c1"), ("blank-seller", "c1"),
    ], ["order_id", "customer_id"])
    write(tmp_path, "order_items", [
        ("001", "s1"), ("001", "s1"), ("multi", "s1"), ("multi", "s2"),
        ("missing-seller", "absent"), ("missing-coords", "s1"),
        ("missing-state", "s1"), ("same", "s1"), ("blank-seller", ""),
    ], ["order_id", "seller_id"])
    write(tmp_path, "customers", [
        ("c1", "00002", "RJ"), ("c2", "99999", "SP"),
        ("c3", "2", ""), ("c4", "1", "SP"),
    ], ["customer_id", "customer_zip_code_prefix", "customer_state"])
    write(tmp_path, "sellers", [("s1", "00001", "SP"), ("s2", "2", "RJ")],
          ["seller_id", "seller_zip_code_prefix", "seller_state"])
    write(tmp_path, "geolocation", [
        ("1", 0, -1), ("00001", 0, 1), ("2", 0, 1),
        ("00002", 0, 2), ("2", 0, 3),
        ("2", 91, 150), ("2", "inf", 80), ("2", 0, "nan"),
    ], ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng"])
    return tmp_path


def test_distinct_order_grain_median_distance_and_text_ids(raw):
    result = geography(raw, pd.Series(["001", "001", "same", "absent"]))
    assert result.columns.tolist() == [
        "order_id", "route", "distance_km", "distance_known", "interstate", "route_known",
    ]
    assert result.order_id.tolist() == ["001", "same", "absent"]
    a, same, absent = result.to_dict("records")
    assert a["route"] == "SP>RJ"
    assert a["distance_km"] == pytest.approx(6371.0088 * np.radians(2))
    assert (a["distance_known"], a["interstate"], a["route_known"]) == (1, 1, 1)
    assert same["route"] == "SP>SP"
    assert same["distance_km"] == 0
    assert (same["distance_known"], same["interstate"], same["route_known"]) == (1, 0, 1)
    assert pd.isna(absent["route"])
    assert all(absent[k] == 0 for k in ["distance_km", "distance_known", "interstate", "route_known"])


def test_multiple_or_missing_sellers_and_items_are_unknown(raw):
    result = geography(raw, pd.Series(["multi", "missing-seller", "no-items", "blank-seller"]))
    assert len(result) == 4
    assert result.route.isna().all()
    assert result.drop(columns=["order_id", "route"]).eq(0).all().all()


def test_route_and_coordinate_knowledge_are_independent(raw):
    result = geography(raw, pd.Series(["missing-coords", "missing-state"]))
    assert result.route.iloc[0] == "SP>SP"
    assert pd.isna(result.route.iloc[1])
    assert result.route_known.tolist() == [1, 0]
    assert result.distance_known.tolist() == [0, 1]
    assert result.interstate.tolist() == [0, 0]
    assert result.distance_km.iloc[0] == 0
    assert result.distance_km.iloc[1] > 0


def test_empty_request_and_invalid_ids(raw):
    assert geography(Path("does-not-exist"), pd.Series([], dtype=str)).empty
    for ids in [[None], [1], [""]]:
        with pytest.raises(ValueError, match="order_id"):
            geography(raw, pd.Series(ids))


@pytest.mark.parametrize("table,key", [("orders", "order_id"), ("customers", "customer_id"), ("sellers", "seller_id")])
def test_duplicate_lookup_keys_fail_instead_of_multiplying_rows(raw, table, key):
    path = raw / f"olist_{table}_dataset.csv"
    rows = pd.read_csv(path, dtype=str, keep_default_na=False)
    pd.concat([rows, rows.iloc[:1]], ignore_index=True).to_csv(path, index=False)
    with pytest.raises(ValueError, match=f"duplicate {key}"):
        geography(raw, pd.Series(["001"]))


def test_outcomes_and_temporal_columns_are_not_inputs(raw):
    before = geography(raw, pd.Series(["001"]))
    path = raw / "olist_orders_dataset.csv"
    orders = pd.read_csv(path, dtype=str, keep_default_na=False)
    orders["order_status"] = "canceled"
    orders["order_delivered_customer_date"] = "2099-01-01"
    orders["order_purchase_timestamp"] = "2099-01-01"
    orders.to_csv(path, index=False)
    pd.testing.assert_frame_equal(before, geography(raw, pd.Series(["001"])))


@pytest.mark.skipif(os.getenv("FULFILMENT_PRIVATE_TESTS") != "1", reason="Private data checks require opt-in")
def test_real_data_smoke_uses_pre_2018_orders_only():
    raw = Path(__file__).resolve().parents[2] / "data" / "raw"
    if not (raw / "olist_geolocation_dataset.csv").exists():
        pytest.skip("local Olist source unavailable")
    orders = pd.read_csv(raw / "olist_orders_dataset.csv", dtype=str,
                         usecols=["order_id", "order_purchase_timestamp"], keep_default_na=False)
    purchased = pd.to_datetime(orders.order_purchase_timestamp, errors="raise")
    ids = orders.loc[purchased.lt(pd.Timestamp("2018-01-01")), "order_id"].head(100)
    assert len(ids) == 100
    result = geography(raw, ids)
    assert result.order_id.tolist() == ids.tolist()
    assert len(result) == result.order_id.nunique() == 100
    assert np.isfinite(result.distance_km).all()
    assert result.distance_km.ge(0).all()
    assert result.distance_known.isin([0, 1]).all()
    assert result.route_known.isin([0, 1]).all()
    assert result.interstate.le(result.route_known).all()
    assert result.distance_known.any()


def test_missing_customer_and_partly_missing_seller_cannot_gain_features(raw):
    orders_path = raw / "olist_orders_dataset.csv"
    orders = pd.read_csv(orders_path, dtype=str, keep_default_na=False)
    orders.loc[orders.order_id.eq("001"), "customer_id"] = "absent"
    orders.to_csv(orders_path, index=False)
    items_path = raw / "olist_order_items_dataset.csv"
    items = pd.read_csv(items_path, dtype=str, keep_default_na=False)
    items = pd.concat([items, pd.DataFrame([{"order_id": "same", "seller_id": ""}])])
    items.to_csv(items_path, index=False)
    result = geography(raw, pd.Series(["001", "same"], index=[8, 8]))
    assert result.order_id.tolist() == ["001", "same"]
    assert result.route.isna().all()
    assert result.drop(columns=["order_id", "route"]).eq(0).all().all()


def test_no_valid_coordinates_falls_back_to_zero(raw):
    write(raw, "geolocation", [("1", 100, 0), ("2", 0, "bad")],
          ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng"])
    result = geography(raw, pd.Series(["001"]))
    assert result.route.tolist() == ["SP>RJ"]
    assert result.distance_known.tolist() == [0]
    assert result.distance_km.tolist() == [0]
