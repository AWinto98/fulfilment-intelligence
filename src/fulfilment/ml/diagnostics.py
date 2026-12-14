"""Compare two saved queues across one complete evaluation period."""

import pandas as pd


_OUTCOMES = ("late", "on_time", "unknown")
_SELECTIONS = {"deadline": "deadline_selected", "model": "model_selected"}
_COLUMNS = (
    "cutoff", "order_id", "deadline", "outcome", "milestone", "seller_count",
    *_SELECTIONS.values(),
)


def _outcome_counts(rows):
    counts = rows["outcome"].value_counts()
    return {outcome: int(counts.get(outcome, 0)) for outcome in _OUTCOMES}


def _median_hours(durations):
    if durations.empty:
        return None
    return float(durations.median().total_seconds() / 3600)


def diagnose(frame: pd.DataFrame) -> dict:
    """Summarise distinct late orders, first-alert timing and investigation slots.

    The frame includes unselected candidates. First alerts reset at the start of
    the supplied period and are computed independently for each strategy.
    Positive paired warning differences mean the model alerted earlier.
    """
    missing = set(_COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"Missing diagnostic columns {sorted(missing)}")
    if frame.loc[:, list(_COLUMNS)].isna().any().any():
        raise ValueError("Diagnostic rows require nonnull values")
    if frame.duplicated(["cutoff", "order_id"]).any():
        raise ValueError("Duplicate candidate (cutoff, order_id)")
    if not frame["outcome"].isin(_OUTCOMES).all():
        raise ValueError("Invalid diagnostic outcome")
    for column in _SELECTIONS.values():
        if len(frame) and pd.api.types.infer_dtype(frame[column]) != "boolean":
            raise ValueError(f"{column} must contain booleans")
    consistency = frame.groupby("order_id")[["outcome", "deadline"]].nunique()
    if consistency.gt(1).any().any():
        raise ValueError("Inconsistent outcome or deadline for an order")

    ordered = frame.sort_values("cutoff", kind="stable")
    late_orders = pd.Index(frame.loc[frame["outcome"].eq("late"), "order_id"].unique())
    first_late = {}
    slots = {}
    for strategy, column in _SELECTIONS.items():
        selected = ordered.loc[ordered[column]]
        repeats = selected.duplicated("order_id")
        first = selected.loc[~repeats]
        first_late[strategy] = first.loc[first["outcome"].eq("late")].set_index("order_id")
        slots[strategy] = {"first": _outcome_counts(first),
                           "repeat": _outcome_counts(selected.loc[repeats])}

    deadline = first_late["deadline"]
    model = first_late["model"]
    both = deadline.index.intersection(model.index)
    differences = deadline.loc[both, "cutoff"] - model.loc[both, "cutoff"]
    exclusive_profiles = {}
    for strategy, other in (("deadline", "model"), ("model", "deadline")):
        first = first_late[strategy]
        exclusive = first.loc[first.index.difference(first_late[other].index)]
        milestones = exclusive["milestone"].value_counts().sort_index()
        exclusive_profiles[f"{strategy}_only"] = {
            "first_alert_milestones": {str(name): int(count) for name, count in milestones.items()
                                       if count},
            "multi_seller": int(exclusive["seller_count"].gt(1).sum()),
        }

    zero = pd.Timedelta(0)
    return {
        "late_order_overlap": {
            "both": len(both),
            "deadline_only": len(deadline) - len(both),
            "model_only": len(model) - len(both),
            "neither": len(late_orders.difference(deadline.index.union(model.index))),
        },
        "paired_warning_hours": {
            "count": len(both),
            "model_earlier": int(differences.gt(zero).sum()),
            "same_time": int(differences.eq(zero).sum()),
            "deadline_earlier": int(differences.lt(zero).sum()),
            "median_model_minus_deadline_hours": _median_hours(differences),
        },
        "median_first_late_warning_hours": {
            strategy: _median_hours(first["deadline"] - first["cutoff"])
            for strategy, first in first_late.items()
        },
        "exclusive_late_profiles": exclusive_profiles,
        "slots": slots,
    }
