"""Build cutoff-visible predictors and chronological, order-disjoint splits."""

import csv
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.api.types import is_complex_dtype, is_datetime64_dtype, is_numeric_dtype


FEATURES = [
    "age_hours",
    "remaining_hours",
    "approved",
    "handed_off",
    "hours_since_approval",
    "hours_since_handoff",
    "seller_n",
    "seller_count",
    "seller_rate_delta",
    "ambiguous",
]

VALIDATION_START = pd.Timestamp("2018-01-01")
TEST_START = pd.Timestamp("2018-04-02")
TEST_STOP = pd.Timestamp("2018-07-02")
OBSERVATION_END = pd.Timestamp("2018-10-31 23:59:59")

_KEY = ["cutoff", "order_id"]
_CONTEXT = [*_KEY, "deadline"]
_RAW_PREDICTORS = ["age_hours", "remaining_hours", "seller_n", "seller_count"]
_NUMERIC_INPUTS = [*_RAW_PREDICTORS, "seller_rate", "market_rate"]
_RAW_FEATURES = [*_CONTEXT, *_NUMERIC_INPUTS, "approved_at", "handoff_at", "ambiguous"]


def _check_columns(columns, required, optional=()):
    names = pd.Index(columns)
    if names.has_duplicates:
        raise ValueError("duplicate columns")
    forbidden = set(names).difference(required, optional)
    if forbidden:
        raise ValueError(f"forbidden columns: {sorted(forbidden, key=str)}")
    missing = set(required).difference(names)
    if missing:
        raise ValueError(f"missing columns: {sorted(missing)}")


def _read_csv(path: Path, required, optional=()) -> pd.DataFrame:
    with path.open(newline="", encoding="utf-8-sig") as source:
        _check_columns(next(csv.reader(source), []), required, optional)
        source.seek(0)
        frame = pd.read_csv(source, usecols=required, dtype={"order_id": str}, keep_default_na=False)
    if frame["order_id"].str.strip().eq("").any():
        raise ValueError("missing order_id")
    return frame


def _timestamps(values: pd.Series, *, optional: bool = False) -> pd.Series:
    parsed = pd.to_datetime(values.replace("", pd.NaT), format="ISO8601")
    if not is_datetime64_dtype(parsed.dtype):
        raise ValueError(f"{values.name} must use dataset wall time")
    if not optional and parsed.isna().any():
        raise ValueError(f"missing {values.name}")
    return parsed


def matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Select finite, real-valued predictors in model feature order."""
    _check_columns(df.columns, FEATURES, [*_CONTEXT, "target"])
    predictors = df.loc[:, FEATURES]
    if not predictors.empty:
        for name, dtype in predictors.dtypes.items():
            if not is_numeric_dtype(dtype) or is_complex_dtype(dtype):
                raise ValueError(f"predictor {name} must be numeric")
    predictors = predictors.astype("float64")
    if not np.isfinite(predictors.to_numpy()).all():
        raise ValueError("predictors must be finite")
    return predictors


def read_features(path: Path) -> pd.DataFrame:
    """Read a phase 03 feature export without reading any outcome data."""
    raw = _read_csv(path, _RAW_FEATURES, ["milestone", "seller_id"])
    data = raw.loc[:, _CONTEXT].copy()
    data["cutoff"] = _timestamps(raw["cutoff"])
    data["deadline"] = _timestamps(raw["deadline"])
    if data.duplicated(_KEY).any():
        raise ValueError("duplicate snapshot key (cutoff, order_id)")
    if data["deadline"].le(data["cutoff"]).any():
        raise ValueError("snapshot deadline must follow cutoff")

    numeric = raw.loc[:, _NUMERIC_INPUTS].apply(pd.to_numeric)
    data[_RAW_PREDICTORS] = numeric[_RAW_PREDICTORS]
    data["seller_rate_delta"] = numeric["seller_rate"] - numeric["market_rate"]
    data["ambiguous"] = raw["ambiguous"].astype(str).str.lower().map(
        {"t": 1, "f": 0, "true": 1, "false": 0}
    )
    if data["ambiguous"].isna().any():
        raise ValueError("invalid ambiguous flag")

    for source, flag, hours in (
        ("approved_at", "approved", "hours_since_approval"),
        ("handoff_at", "handed_off", "hours_since_handoff"),
    ):
        event = _timestamps(raw[source], optional=True)
        elapsed = (data["cutoff"] - event) / pd.Timedelta(hours=1)
        if elapsed.lt(0).any():
            raise ValueError(f"{source} follows snapshot cutoff")
        data[flag] = event.notna()
        data[hours] = elapsed.fillna(0)

    data[FEATURES] = matrix(data)
    return data.loc[:, [*_CONTEXT, *FEATURES]].sort_values(_KEY, ignore_index=True)


def _partition(
    eligible: pd.DataFrame,
    later_orders: pd.Series,
    received_at: pd.Series,
    label_cutoff: pd.Timestamp,
    *,
    labelled_only: bool = False,
) -> tuple[pd.DataFrame, dict[str, int]]:
    data = eligible.loc[~eligible["order_id"].isin(later_orders)].copy()
    received = received_at.loc[data.index]
    known = received.lt(label_cutoff)
    data["target"] = received.ge(data["deadline"]).astype("float64").where(known)

    unavailable_labels = int((~known).sum())
    purged_rows = len(eligible) - len(data)
    if labelled_only:
        data = data.loc[known]

    orders = data["order_id"].nunique()
    stats = {
        "eligible_rows": len(eligible),
        "purged_rows": purged_rows,
        "unavailable_labels": unavailable_labels,
        "rows": len(data),
        "orders": orders,
        "repeated_snapshots": len(data) - orders,
        "labelled_rows": int(data["target"].notna().sum()),
        "late_rows": int(data["target"].eq(1).sum()),
        "on_time_rows": int(data["target"].eq(0).sum()),
    }
    return data.reset_index(drop=True), stats


def load(run: Path, labels: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """Join received timestamps separately, with label visibility fixed by split."""
    data = read_features(run / "features.csv")
    outcomes = _read_csv(labels, ["order_id", "received_at"])
    outcomes["received_at"] = _timestamps(outcomes["received_at"])
    if outcomes["order_id"].duplicated().any():
        raise ValueError("duplicate order_id in labels")
    receipts = outcomes.set_index("order_id")["received_at"]
    received_at = receipts.reindex(data["order_id"]).set_axis(data.index)
    if received_at.le(data["cutoff"]).any():
        raise ValueError("eligible snapshot at or after its receipt")

    cutoff = data["cutoff"]
    development = data.loc[cutoff.lt(VALIDATION_START)]
    validation = data.loc[cutoff.ge(VALIDATION_START) & cutoff.lt(TEST_START)]
    evaluation = data.loc[cutoff.ge(TEST_START) & cutoff.lt(TEST_STOP)]
    later_orders = pd.concat([validation["order_id"], evaluation["order_id"]], ignore_index=True)

    train, train_stats = _partition(
        development, later_orders, received_at, VALIDATION_START, labelled_only=True
    )
    val, val_stats = _partition(validation, evaluation["order_id"], received_at, TEST_START)
    test, test_stats = _partition(
        evaluation, evaluation["order_id"].iloc[:0], received_at,
        OBSERVATION_END + pd.Timedelta(nanoseconds=1),
    )

    train_ids = set(train["order_id"])
    val_ids = set(val["order_id"])
    test_ids = set(test["order_id"])
    assert train_ids.isdisjoint(val_ids | test_ids) and val_ids.isdisjoint(test_ids)
    return train, val, test, {
        "train": train_stats,
        "validation": val_stats,
        "test": test_stats,
        "outside_window_rows": int(cutoff.ge(TEST_STOP).sum()),
    }
