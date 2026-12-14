"""Static order geography, with explicit unknown flags and no outcome inputs.

Seller/customer locations and ZIP-prefix coordinates are treated as static lookup
attributes. Their historical availability cannot be established from Olist. ZIP
coordinates use medians of valid coordinate pairs, not delivery observations.
"""

from pathlib import Path

import numpy as np
import pandas as pd


_COLUMNS = ["order_id", "route", "distance_km", "distance_known", "interstate", "route_known"]


def _read(raw: Path, table: str, columns: list[str]) -> pd.DataFrame:
    return pd.read_csv(
        raw / f"olist_{table}_dataset.csv", usecols=columns, dtype=str,
        keep_default_na=False,
    )


def _lookup(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    if frame[key].duplicated().any():
        raise ValueError(f"duplicate {key} in geography lookup")
    return frame.set_index(key)


def _zip(values: pd.Series) -> pd.Series:
    values = values.str.strip()
    return values.where(values.str.fullmatch(r"\d{1,5}"), "").str.zfill(5).replace("00000", "")


def geography(raw: Path, order_ids: pd.Series) -> pd.DataFrame:
    """Return one row per distinct requested text ID, preserving request order.

    Multi-seller, missing-seller and unrecognised orders receive unknown features.
    Repeated items for the same seller do not create multiple routes. Missing
    states affect route knowledge independently of coordinate availability.
    """
    if order_ids.isna().any() or not order_ids.map(lambda value: isinstance(value, str)).all():
        raise ValueError("order_ids must contain nonmissing text IDs")
    if order_ids.str.strip().eq("").any():
        raise ValueError("missing order_id")
    result = pd.DataFrame({"order_id": order_ids.drop_duplicates().to_numpy()})
    result["route"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["distance_km"] = 0.0
    result[["distance_known", "interstate", "route_known"]] = 0
    if result.empty:
        return result.loc[:, _COLUMNS]

    orders = _read(raw, "orders", ["order_id", "customer_id"])
    orders = _lookup(orders.loc[orders["order_id"].isin(result["order_id"])], "order_id")
    items = _read(raw, "order_items", ["order_id", "seller_id"])
    items = items.loc[items["order_id"].isin(result["order_id"])].drop_duplicates()
    counts = items.groupby("order_id")["seller_id"].nunique()
    single = items.loc[items["order_id"].map(counts).eq(1)].set_index("order_id")["seller_id"]
    customers = _lookup(_read(raw, "customers", [
        "customer_id", "customer_zip_code_prefix", "customer_state",
    ]), "customer_id")
    sellers = _lookup(_read(raw, "sellers", [
        "seller_id", "seller_zip_code_prefix", "seller_state",
    ]), "seller_id")
    # Missing identifiers must never match a malformed blank lookup key.
    customer_id = result["order_id"].map(orders["customer_id"]).replace("", pd.NA)
    seller_id = result["order_id"].map(single).replace("", pd.NA)
    single_known = seller_id.notna() & seller_id.isin(sellers.index) & result["order_id"].isin(orders.index)
    seller_state = seller_id.map(sellers["seller_state"]).fillna("").str.strip()
    customer_state = customer_id.map(customers["customer_state"]).fillna("").str.strip()
    route_known = single_known & seller_state.ne("") & customer_state.ne("")
    result.loc[route_known, "route"] = seller_state[route_known] + ">" + customer_state[route_known]
    result["route_known"] = route_known.astype("int64")
    result["interstate"] = (route_known & seller_state.ne(customer_state)).astype("int64")

    coordinates = _read(raw, "geolocation", [
        "geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng",
    ])
    coordinates["zip"] = _zip(coordinates["geolocation_zip_code_prefix"])
    coordinates["lat"] = pd.to_numeric(coordinates["geolocation_lat"], errors="coerce")
    coordinates["lng"] = pd.to_numeric(coordinates["geolocation_lng"], errors="coerce")
    valid = coordinates["lat"].between(-90, 90) & coordinates["lng"].between(-180, 180) & coordinates["zip"].ne("")
    medians = coordinates.loc[valid].groupby("zip")[["lat", "lng"]].median()
    seller_zip = _zip(seller_id.map(sellers["seller_zip_code_prefix"]).fillna(""))
    customer_zip = _zip(customer_id.map(customers["customer_zip_code_prefix"]).fillna(""))
    lat1, lon1 = seller_zip.map(medians["lat"]), seller_zip.map(medians["lng"])
    lat2, lon2 = customer_zip.map(medians["lat"]), customer_zip.map(medians["lng"])
    distance_known = single_known & lat1.notna() & lon1.notna() & lat2.notna() & lon2.notna()
    lat1, lon1, lat2, lon2 = [np.radians(v[distance_known]) for v in (lat1, lon1, lat2, lon2)]
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    result.loc[distance_known, "distance_km"] = 6371.0088 * 2 * np.arcsin(np.sqrt(a.clip(0, 1)))
    result["distance_known"] = distance_known.astype("int64")
    return result.loc[:, _COLUMNS]
