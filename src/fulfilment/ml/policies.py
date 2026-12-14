"""Replay morning investigation policies using only observable candidate columns."""

from __future__ import annotations

from numbers import Integral

import numpy as np
import pandas as pd
from pandas.api.types import is_datetime64_any_dtype, is_numeric_dtype

POLICIES = ("daily", "skip_one", "skip_two", "milestone", "reserve", "once")
_REQUIRED = ("cutoff", "order_id", "deadline", "milestone", "risk")


def replay(frame: pd.DataFrame, capacity: int = 100) -> dict[str, pd.DataFrame]:
    """Return each policy's selected rows, ordered by cutoff and one-based rank.

    Every morning ranks higher risk first, then earlier deadline and text order ID.
    Cooldowns skip one or two full calendar mornings following a selection.
    Milestone re-entry requires a value different from the last selected value.
    Reserve guarantees ceil(25% of capacity) never-selected orders when available,
    then fills remaining slots in rank order. All policies retain history across
    the complete input, including fold boundaries, and may leave slots unfilled.
    Input rows are never mutated, and outcome columns are never inspected.
    """
    if isinstance(capacity, bool) or not isinstance(capacity, Integral) or capacity < 1:
        raise ValueError("capacity must be a positive integer")
    missing = set(_REQUIRED).difference(frame.columns)
    if missing:
        raise ValueError(f"missing replay columns: {sorted(missing)}")
    if not frame.columns.is_unique:
        raise ValueError("replay columns must be unique")
    for column in ("cutoff", "deadline"):
        if not is_datetime64_any_dtype(frame[column]) or frame[column].isna().any():
            raise ValueError(f"{column} must contain nonmissing datetimes")
    for column in ("order_id", "milestone"):
        if not frame[column].map(lambda value: isinstance(value, str)).all():
            raise ValueError(f"{column} must contain strings")
    if (not is_numeric_dtype(frame.risk) or frame.risk.isna().any()
            or not np.isfinite(frame.risk.to_numpy(dtype=float)).all()):
        raise ValueError("risk must contain finite numeric values")
    if frame.duplicated(["cutoff", "order_id"]).any():
        raise ValueError("duplicate snapshot key (cutoff, order_id)")

    ordered = frame.sort_values(
        ["cutoff", "risk", "deadline", "order_id"],
        ascending=[True, False, True, True],
    ).reset_index(drop=True)
    ids = ordered.order_id.to_numpy()
    milestones = ordered.milestone.to_numpy()
    selections: dict[str, list[int]] = {name: [] for name in POLICIES}
    # Separate state for each policy: an alert in one queue cannot affect another.
    cooldowns: dict[str, dict[str, int]] = {"skip_one": {}, "skip_two": {}}
    last_milestone: dict[str, str] = {}
    seen_once: set[str] = set()
    seen_reserve: set[str] = set()
    quota = (int(capacity) + 3) // 4

    for cutoff, group in ordered.groupby("cutoff", sort=False):
        positions = group.index.to_numpy()
        selections["daily"].extend(positions[:capacity])
        day = cutoff.date().toordinal()
        for policy, skip in (("skip_one", 1), ("skip_two", 2)):
            last = cooldowns[policy]
            selected = []
            for position in positions:
                order_id = ids[position]
                if order_id not in last or day - last[order_id] > skip:
                    selected.append(position)
                    last[order_id] = day
                    if len(selected) == capacity:
                        break
            selections[policy].extend(selected)

        selected = []
        for position in positions:
            order_id = ids[position]
            milestone = milestones[position]
            if order_id not in last_milestone or last_milestone[order_id] != milestone:
                selected.append(position)
                last_milestone[order_id] = milestone
                if len(selected) == capacity:
                    break
        selections["milestone"].extend(selected)

        selected = []
        for position in positions:
            order_id = ids[position]
            if order_id not in seen_once:
                selected.append(position)
                seen_once.add(order_id)
                if len(selected) == capacity:
                    break
        selections["once"].extend(selected)

        reserved = []
        for position in positions:
            if ids[position] not in seen_reserve:
                reserved.append(position)
                if len(reserved) == quota:
                    break
        chosen = set(reserved)
        for position in positions:
            if len(chosen) == capacity:
                break
            chosen.add(position)
        selected = sorted(chosen)
        selections["reserve"].extend(selected)
        seen_reserve.update(ids[position] for position in selected)

    results = {}
    for policy, positions in selections.items():
        queue = ordered.iloc[positions].copy().reset_index(drop=True)
        queue["rank"] = queue.groupby("cutoff", sort=False).cumcount() + 1
        results[policy] = queue
    return results
