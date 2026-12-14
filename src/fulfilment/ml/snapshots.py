"""Reconstruct the simulation's cutoff-visible model inputs from Olist CSVs."""

from pathlib import Path

import numpy as np
import pandas as pd

from .data import FEATURES


_CONTEXT = ["cutoff", "order_id", "deadline"]
_ORDER_DATES = {
    "order_purchase_timestamp": "purchased_at",
    "order_approved_at": "approved_at",
    "order_delivered_carrier_date": "handoff_at",
    "order_delivered_customer_date": "received_at",
    "order_estimated_delivery_date": "deadline",
}
_SOURCE_TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2} (?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
_HOUR = pd.Timedelta(hours=1)
_MIN_SELLER_RECEIPTS = 20


def _read(raw: Path, table: str, columns: list[str]) -> pd.DataFrame:
    return pd.read_csv(
        raw / f"olist_{table}_dataset.csv", usecols=columns, dtype=str,
        keep_default_na=False,
    )


def _orders(raw: Path) -> pd.DataFrame:
    orders = _read(raw, "orders", ["order_id", *_ORDER_DATES]).rename(columns=_ORDER_DATES)
    if orders["order_id"].str.strip().eq("").any() or orders["order_id"].duplicated().any():
        raise ValueError("raw orders require nonblank unique order IDs")
    for column in _ORDER_DATES.values():
        values = orders[column]
        orders[column] = pd.to_datetime(
            values.where(values.str.fullmatch(_SOURCE_TIME)),
            format="%Y-%m-%d %H:%M:%S", errors="coerce",
        ).astype("datetime64[us]")
    orders["deadline"] = orders["deadline"].dt.normalize() + pd.Timedelta(days=1)
    return orders


def _links(raw: Path) -> pd.DataFrame:
    items = _read(raw, "order_items", ["order_id", "order_item_id", "seller_id"])
    item_ids = items["order_item_id"].str.lstrip("0")
    item_number = pd.to_numeric(item_ids.where(item_ids.str.fullmatch(r"[0-9]{1,10}")))
    if items["order_id"].str.strip().eq("").any() or not item_number.between(1, 2**31 - 1).all():
        raise ValueError("raw order items require nonblank order IDs and valid item numbers")
    if items.assign(order_item_id=item_number).duplicated(["order_id", "order_item_id"]).any():
        raise ValueError("duplicate raw order item key")
    # Seller links are derived from order items, independently of the seller registry.
    return items.loc[items["seller_id"].str.strip().ne(""), ["order_id", "seller_id"]].drop_duplicates()


def _eligible(orders: pd.DataFrame, mornings: pd.DatetimeIndex) -> pd.DataFrame:
    # Each order is eligible over a contiguous interval of mornings. The purchase
    # time is inclusive, while its deadline and receipt time both close the order.
    first = mornings.searchsorted(orders["purchased_at"])
    end = np.minimum(
        mornings.searchsorted(orders["deadline"]), mornings.searchsorted(orders["received_at"]),
    )
    eligible = (first < end) & orders["deadline"].notna().to_numpy()
    count = (end - first)[eligible]
    # Expand just the eligible intervals without forming an orders-by-mornings join.
    positions = np.repeat(np.flatnonzero(eligible), count)
    interval_starts = count.cumsum() - count
    offsets = np.arange(len(positions)) - np.repeat(interval_starts, count)
    snapshots = orders.drop(columns="received_at").iloc[positions].reset_index(drop=True)
    snapshots["cutoff"] = mornings.take(first[positions] + offsets)
    return snapshots


def _seller_features(snapshots: pd.DataFrame, orders: pd.DataFrame, links: pd.DataFrame) -> pd.DataFrame:
    visible = (
        orders["received_at"].ge(orders["purchased_at"])
        & orders["received_at"].le(snapshots["cutoff"].max())
        & orders["deadline"].notna()
    )
    receipts = orders.loc[visible, ["order_id", "received_at"]].sort_values("received_at")
    receipts["late"] = receipts["received_at"].ge(orders.loc[receipts.index, "deadline"]).astype(int)

    cutoffs = snapshots[["cutoff"]].drop_duplicates().sort_values("cutoff")
    market_history = receipts[["received_at"]].assign(
        market_rate=receipts["late"].cumsum() / np.arange(1, len(receipts) + 1),
    )
    # The last match at a timestamp includes all receipts tied at that time.
    market = pd.merge_asof(cutoffs, market_history, left_on="cutoff", right_on="received_at")
    market_rate = snapshots["cutoff"].map(market.set_index("cutoff")["market_rate"]).fillna(0)

    history = receipts.merge(links, on="order_id").sort_values("received_at")
    sellers = history.groupby("seller_id", sort=False)
    history["seller_n"] = sellers.cumcount() + 1
    history["rate"] = sellers["late"].cumsum() / history["seller_n"]

    active = snapshots[["cutoff", "order_id"]].merge(links, on="order_id")
    keys = active[["cutoff", "seller_id"]].drop_duplicates().sort_values("cutoff")
    support = pd.merge_asof(
        keys, history[["received_at", "seller_id", "seller_n", "rate"]],
        left_on="cutoff", right_on="received_at", by="seller_id",
    )
    support["seller_n"] = support["seller_n"].fillna(0)
    support["rate"] = support["rate"].where(support["seller_n"].ge(_MIN_SELLER_RECEIPTS))
    chosen = (
        active.merge(support.drop(columns="received_at"), on=["cutoff", "seller_id"])
        .sort_values(["rate", "seller_n", "seller_id"], ascending=[False, False, True])
        .drop_duplicates(["cutoff", "order_id"])
        .set_index(["cutoff", "order_id"])
        .reindex(pd.MultiIndex.from_frame(snapshots[["cutoff", "order_id"]]))
        .set_axis(snapshots.index)
    )
    return pd.DataFrame({
        "seller_count": snapshots["order_id"].map(links.groupby("order_id").size()).fillna(0),
        "seller_n": chosen["seller_n"].fillna(0),
        "seller_rate_delta": chosen["rate"].fillna(market_rate) - market_rate,
    })


def build_snapshots(raw: Path, start: pd.Timestamp, stop: pd.Timestamp) -> pd.DataFrame:
    """Return model features for 09:00 mornings in the local date range [start, stop).

    Bounds are timezone-naive midnights in dataset wall time. History includes
    receipts from before the requested start. No final statuses, raw receipt
    timestamps, or labels are included in the returned frame.
    """
    start, stop = pd.Timestamp(start), pd.Timestamp(stop)
    if any(pd.isna(day) or day.tz is not None or day != day.normalize() for day in (start, stop)):
        raise ValueError("snapshot bounds must be timezone-naive midnights")
    if stop < start:
        raise ValueError("snapshot stop precedes start")
    morning = pd.Timedelta(hours=9)
    mornings = pd.date_range(start + morning, stop + morning, inclusive="left", freq="D").as_unit("us")
    orders = _orders(raw)
    links = _links(raw)
    snapshots = _eligible(orders, mornings)
    cutoff = snapshots["cutoff"]
    purchase = snapshots["purchased_at"]
    approved = snapshots["approved_at"].where(snapshots["approved_at"].le(cutoff))
    handoff = snapshots["handoff_at"].where(snapshots["handoff_at"].le(cutoff))

    features = snapshots[_CONTEXT].assign(
        age_hours=(cutoff - purchase) / _HOUR,
        remaining_hours=(snapshots["deadline"] - cutoff) / _HOUR,
        approved=approved.notna(),
        handed_off=handoff.notna(),
        hours_since_approval=((cutoff - approved) / _HOUR).fillna(0),
        hours_since_handoff=((cutoff - handoff) / _HOUR).fillna(0),
        ambiguous=approved.lt(purchase) | (handoff.notna() & (approved.isna() | handoff.lt(approved))),
    )
    seller_features = _seller_features(snapshots, orders, links)
    features = pd.concat([features, seller_features], axis=1).loc[:, [*_CONTEXT, *FEATURES]]
    return features.astype({name: "float64" for name in FEATURES}).sort_values(
        ["cutoff", "order_id"], ignore_index=True,
    )
