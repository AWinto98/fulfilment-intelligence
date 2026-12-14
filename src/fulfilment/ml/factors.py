"""Present signed model contributions without changing their explanatory units.

Descriptions concern associations with the model output, not causes of delay.
All observations refer to the snapshot identified by ``evidence_ref``.
"""

from __future__ import annotations

import math
from typing import Literal, TypedDict

from fulfilment.ml.data import FEATURES


class FeatureInfo(TypedDict):
    group: str
    unit: str
    description: str


class Factor(TypedDict):
    feature: str
    value: dict[str, float]
    direction: Literal["increases", "decreases", "neutral"]
    contribution: float
    unit: Literal["log_odds"]
    evidence_ref: str
    description: str


class FactorSummary(TypedDict):
    factors: list[Factor]
    increasing: Factor | None
    decreasing: Factor | None
    remainder: float


FEATURE_MAP: dict[str, FeatureInfo] = {
    "age_hours": {"group": "age_hours", "unit": "hours", "description": "Hours since purchase at cutoff."},
    "remaining_hours": {"group": "remaining_hours", "unit": "hours", "description": "Hours from cutoff to the exclusive promised deadline."},
    "approved": {"group": "approval", "unit": "indicator", "description": "Whether approval is recorded by cutoff."},
    "handed_off": {"group": "handoff", "unit": "indicator", "description": "Whether carrier handoff is recorded by cutoff."},
    "hours_since_approval": {"group": "approval", "unit": "hours", "description": "Hours since recorded approval. Zero is a placeholder when approval is unobserved."},
    "hours_since_handoff": {"group": "handoff", "unit": "hours", "description": "Hours since recorded handoff. Zero is a placeholder when handoff is unobserved."},
    "seller_n": {"group": "seller_history", "unit": "deliveries", "description": "Selected seller's observable delivery sample. Support below 20 uses the market rate."},
    "seller_rate_delta": {"group": "seller_history", "unit": "fraction", "description": "Selected seller late share minus observable market late share. Zero fallback below 20 deliveries."},
    "seller_count": {"group": "seller_count", "unit": "sellers", "description": "Number of sellers linked to this order."},
    "ambiguous": {"group": "ambiguous", "unit": "indicator", "description": "Whether the snapshot flags milestone ambiguity."},
}


def _description(group: str, values: dict[str, float]) -> str:
    if group in ("approval", "handoff"):
        flag, elapsed, label = (
            ("approved", "hours_since_approval", "Approval")
            if group == "approval" else ("handed_off", "hours_since_handoff", "Carrier handoff")
        )
        if values[flag] == 0:
            return f"{label} is not recorded by cutoff. The zero duration represents a missing event."
        return f"{label} is recorded by cutoff. Elapsed time is {values[elapsed]:g} hours (zero means observed at cutoff)."
    if group == "seller_history":
        support = values["seller_n"]
        if support < 20:
            return (
                f"Seller history has {support:g} observable deliveries, below the threshold of 20. "
                "The rate uses the market fallback. Sparse history does not establish seller underperformance."
            )
        return (
            f"Seller history has {support:g} observable deliveries. Selected seller late share minus market late share "
            f"is {values['seller_rate_delta']:g} (fraction). This association does not establish seller responsibility."
        )
    if group == "age_hours":
        return f"Order age is {values['age_hours']:g} hours at cutoff."
    if group == "remaining_hours":
        return f"Time to the exclusive promised deadline is {values['remaining_hours']:g} hours at cutoff."
    if group == "seller_count":
        return f"The order has {values['seller_count']:g} linked sellers. This count does not identify responsibility."
    return (
        "The snapshot flags milestone ambiguity. Manual review may be needed."
        if values["ambiguous"] else "The snapshot does not flag milestone ambiguity."
    )


def describe(
    values: dict[str, float], contributions: dict[str, float], evidence_ref: str,
) -> FactorSummary:
    """Group contributions aligned to the complete original model feature schema.

    Inputs must be finite real numbers with exactly the v1 feature names. The
    caller supplies contributions in log odds, already aligned after preprocessing.
    ``remainder`` is the signed sum of all groups except the strongest positive
    and strongest negative group. All groups, including neutral ones, stay in
    ``factors``. Equal magnitudes are ordered by group name.
    """
    expected = set(FEATURES)
    for label, mapping in (("values", values), ("contributions", contributions)):
        if set(mapping) != expected:
            raise ValueError(f"{label} must contain exactly the original model feature names")
        if any(isinstance(v, (str, bytes, complex)) for v in mapping.values()):
            raise ValueError(f"{label} must contain finite real numbers")
        try:
            valid = all(math.isfinite(float(v)) for v in mapping.values())
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{label} must contain finite real numbers") from exc
        if not valid:
            raise ValueError(f"{label} must contain finite real numbers")
    if not isinstance(evidence_ref, str) or not evidence_ref.strip():
        raise ValueError("evidence_ref must be a nonempty string")
    original = {name: float(values[name]) for name in FEATURES}
    for flag in ("approved", "handed_off", "ambiguous"):
        if original[flag] not in (0.0, 1.0):
            raise ValueError(f"{flag} must be an indicator")
    for flag, elapsed in (("approved", "hours_since_approval"), ("handed_off", "hours_since_handoff")):
        if original[elapsed] < 0 or (original[flag] == 0 and original[elapsed] != 0):
            raise ValueError(f"{elapsed} is inconsistent with its milestone indicator")
    groups: dict[str, list[str]] = {}
    for name in FEATURES:
        groups.setdefault(FEATURE_MAP[name]["group"], []).append(name)
    factors: list[Factor] = []
    try:
        for group, names in groups.items():
            total = math.fsum(float(contributions[name]) for name in names)
            if not math.isfinite(total):
                raise ValueError("group contribution must be finite")
            factors.append({
                "feature": group,
                "value": {name: original[name] for name in names},
                "direction": "increases" if total > 0 else "decreases" if total < 0 else "neutral",
                "contribution": total,
                "unit": "log_odds",
                "evidence_ref": evidence_ref,
                "description": _description(group, original),
            })
        factors.sort(key=lambda factor: (-abs(factor["contribution"]), factor["feature"]))
        increasing = next((factor for factor in factors if factor["contribution"] > 0), None)
        decreasing = next((factor for factor in factors if factor["contribution"] < 0), None)
        remainder = math.fsum(
            factor["contribution"] for factor in factors
            if factor is not increasing and factor is not decreasing
        )
        if not math.isfinite(remainder):
            raise ValueError("remainder must be finite")
    except OverflowError as exc:
        raise ValueError("contribution sum must be finite") from exc
    return {"factors": factors, "increasing": increasing, "decreasing": decreasing, "remainder": remainder}


def fallback(sql_reason: str) -> str:
    """Produce stable plain text for unavailable or stale model explanations."""
    reason = " ".join(sql_reason.split())
    return f"Model explanation unavailable. {reason or 'No SQL reason supplied.'}"
