"""Build receipt histories at each snapshot's dataset wall time."""

import numpy as np
import pandas as pd


ROUTE_FEATURES = [
    "route_missing",
    "route_receipt_count",
    "route_label_count",
    "route_late_rate",
    "route_late_uses_route",
    "route_late_available",
    "route_transit_count",
    "route_mean_transit_hours",
    "route_transit_uses_route",
    "route_transit_available",
]
TRANSIT_FEATURES = ["transit_elapsed_over_mean_hours", "transit_slack_hours"]

_MIN_ROUTE_OBSERVATIONS = 5
_TOTALS = ["receipts", "labels", "late", "transits", "transit_hours"]


def _history(keys: pd.DataFrame, receipts: pd.DataFrame, by: str | None) -> pd.DataFrame:
    history = receipts.copy()
    history[_TOTALS] = (
        history.groupby(by, sort=False)[_TOTALS].cumsum()
        if by else history[_TOTALS].cumsum()
    )
    matched = pd.merge_asof(
        keys.sort_values("cutoff"), history,
        left_on="cutoff", right_on="received_at", by=by, allow_exact_matches=True,
    )
    return matched.set_index(list(keys.columns))[_TOTALS]


def _historical_mean(
    route: pd.DataFrame, market: pd.DataFrame, total: str, count: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    supported = route[count].ge(_MIN_ROUTE_OBSERVATIONS).to_numpy()
    numerator = np.where(supported, route[total], market[total])
    denominator = np.where(supported, route[count], market[count])
    available = denominator > 0
    estimate = np.divide(numerator, denominator, out=np.zeros(len(route)), where=available)
    return estimate, supported, available


def route_features(frame: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """Return point-in-time route and transit predictors for eligible snapshots.

    The history includes valid receipts at the cutoff. A snapshot's own order is
    still unreceived at that time. Rate denominators require a known deadline,
    and duration denominators require a handoff between purchase and receipt.
    Each estimate uses its route at five qualifying observations, the market
    when route history is sparse or missing, and zero if neither has support.
    After handoff, the relative features compare elapsed hours with the mean
    duration and subtract estimated time left in transit from time to deadline.
    Both relative features are zero when the duration estimate is unavailable.
    """
    if events["order_id"].duplicated().any():
        raise ValueError("duplicate order_id in receipt history")
    cutoff = frame["cutoff"].astype("datetime64[ns]")
    if cutoff.isna().any():
        raise ValueError("missing snapshot cutoff")
    keys = pd.DataFrame({
        "cutoff": cutoff,
        "route": frame["route"].astype("string").replace("", pd.NA),
    })

    received = events["received_at"].astype("datetime64[ns]")
    purchased = events["purchased_at"].astype("datetime64[ns]")
    visible = received.ge(purchased) & received.le(cutoff.max())
    received, purchased = received[visible], purchased[visible]
    if visible.any():
        known_receipt = frame["order_id"].map(received.set_axis(events.loc[visible, "order_id"]))
        if known_receipt.le(cutoff).any():
            raise ValueError("eligible snapshot at or after its receipt")

    handoff = events.loc[visible, "handoff_at"].astype("datetime64[ns]")
    deadline = events.loc[visible, "deadline"].astype("datetime64[ns]")
    usable_handoff = handoff.ge(purchased) & handoff.le(received)
    transit_hours = (received - handoff.where(usable_handoff)) / pd.Timedelta(hours=1)
    receipts = pd.DataFrame({
        "received_at": received,
        "route": events.loc[visible, "route"].astype("string").replace("", pd.NA),
        "receipts": 1,
        "labels": deadline.notna().astype("int64"),
        "late": received.ge(deadline).astype("int64"),
        "transits": usable_handoff.astype("int64"),
        "transit_hours": transit_hours.fillna(0),
    }).sort_values("received_at")

    market = _history(keys[["cutoff"]].drop_duplicates(), receipts, by=None)
    market = market.reindex(cutoff).fillna(0)
    route = _history(
        keys.dropna(subset=["route"]).drop_duplicates(), receipts.dropna(subset=["route"]), by="route",
    )
    route = route.reindex(pd.MultiIndex.from_frame(keys)).fillna(0)
    late_rate, late_supported, late_available = _historical_mean(route, market, "late", "labels")
    mean_transit, transit_supported, transit_available = _historical_mean(
        route, market, "transit_hours", "transits",
    )

    in_transit = frame["handed_off"].eq(1).to_numpy() & transit_available
    elapsed_over_mean = frame["hours_since_handoff"].to_numpy(dtype="float64") - mean_transit
    slack = frame["remaining_hours"].to_numpy(dtype="float64") - np.maximum(-elapsed_over_mean, 0)
    result = pd.DataFrame({
        "route_missing": keys["route"].isna().to_numpy(),
        "route_receipt_count": route["receipts"].to_numpy(),
        "route_label_count": route["labels"].to_numpy(),
        "route_late_rate": late_rate,
        "route_late_uses_route": late_supported,
        "route_late_available": late_available,
        "route_transit_count": route["transits"].to_numpy(),
        "route_mean_transit_hours": mean_transit,
        "route_transit_uses_route": transit_supported,
        "route_transit_available": transit_available,
        "transit_elapsed_over_mean_hours": np.where(in_transit, elapsed_over_mean, 0),
        "transit_slack_hours": np.where(in_transit, slack, 0),
    }, index=frame.index, dtype="float64")
    if not np.isfinite(result.to_numpy()).all():
        raise ValueError("route features must be finite")
    return result
