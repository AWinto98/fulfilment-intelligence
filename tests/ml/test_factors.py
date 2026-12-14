"""Synthetic checks for presentation grouping and signed accounting."""

import json
import math

import pytest

from fulfilment.ml.data import FEATURES
from fulfilment.ml.factors import FEATURE_MAP, describe, fallback


def inputs():
    values = dict.fromkeys(FEATURES, 0.0)
    values.update(age_hours=24.5, remaining_hours=12.25, seller_count=2.0)
    return values, dict.fromkeys(FEATURES, 0.0)


def by_name(summary):
    return {factor["feature"]: factor for factor in summary["factors"]}


def test_zero_keeps_neutral_groups_and_json_numbers():
    values, contributions = inputs()
    summary = describe(values, contributions, "fixture/order/at-cutoff")
    assert len(summary["factors"]) == 7
    assert summary["increasing"] is summary["decreasing"] is None
    assert summary["remainder"] == 0.0
    assert all(factor["direction"] == "neutral" for factor in summary["factors"])
    assert [factor["feature"] for factor in summary["factors"]] == sorted(by_name(summary))
    assert json.loads(json.dumps(summary, allow_nan=False)) == summary
    assert set(FEATURE_MAP) == set(FEATURES)
    json.dumps(FEATURE_MAP, allow_nan=False)


def test_group_signed_sum_before_ranking_and_tie_breaker():
    values, contributions = inputs()
    contributions.update(approved=3, hours_since_approval=-2, handed_off=-2, age_hours=2)
    summary = describe(values, contributions, "snapshot")
    assert [factor["feature"] for factor in summary["factors"]][:3] == ["age_hours", "handoff", "approval"]
    assert summary["increasing"]["feature"] == "age_hours"
    assert summary["decreasing"]["feature"] == "handoff"
    assert by_name(summary)["approval"]["contribution"] == 1
    assert summary["remainder"] == 1


def test_original_values_align_by_name_regardless_of_mapping_order():
    values, contributions = inputs()
    values.update(approved=1, hours_since_approval=0.25, handed_off=1, hours_since_handoff=0)
    contributions.update(seller_n=-0.25, seller_rate_delta=0.75, approved=0.2, hours_since_approval=0.3)
    first = describe(values, contributions, "snapshot")
    second = describe(dict(reversed(list(values.items()))), dict(reversed(list(contributions.items()))), "snapshot")
    assert first == second
    factors = by_name(first)
    assert factors["approval"]["value"] == {"approved": 1.0, "hours_since_approval": 0.25}
    assert factors["seller_history"]["contribution"] == 0.5
    assert all(factor["evidence_ref"] == "snapshot" and factor["unit"] == "log_odds" for factor in first["factors"])
    flattened = {name: value for factor in first["factors"] for name, value in factor["value"].items()}
    assert flattened == values


@pytest.mark.parametrize("support", [0, 1, 19])
def test_sparse_seller_history_has_explicit_support_caveat(support):
    values, contributions = inputs()
    values["seller_n"] = support
    contributions["seller_n"] = 0.4
    factor = by_name(describe(values, contributions, "snapshot"))["seller_history"]
    assert "below the threshold of 20" in factor["description"]
    assert "market fallback" in factor["description"]
    assert factor["contribution"] == 0.4  # Sparse model effects are still explained.


def test_supported_seller_history_and_multiseller_ambiguity():
    values, contributions = inputs()
    values.update(seller_n=20, seller_rate_delta=0.125, ambiguous=1)
    factors = by_name(describe(values, contributions, "snapshot"))
    assert "0.125 (fraction)" in factors["seller_history"]["description"]
    assert "market fallback" not in factors["seller_history"]["description"]
    assert "Manual review" in factors["ambiguous"]["description"]
    assert factors["seller_count"]["value"] == {"seller_count": 2.0}


def test_missing_and_observed_zero_duration_are_distinct():
    values, contributions = inputs()
    missing = by_name(describe(values, contributions, "snapshot"))
    values.update(approved=1, handed_off=1)
    observed = by_name(describe(values, contributions, "snapshot"))
    for group in ("approval", "handoff"):
        assert "zero duration represents a missing event" in missing[group]["description"]
        assert "zero means observed at cutoff" in observed[group]["description"]


@pytest.mark.parametrize("sign", [-1, 1])
def test_remainder_counts_all_unselected_factors_with_one_direction(sign):
    values, contributions = inputs()
    contributions.update({name: sign * (index + 1) / 8 for index, name in enumerate(FEATURES)})
    summary = describe(values, contributions, "snapshot")
    selected = [factor for factor in (summary["increasing"], summary["decreasing"]) if factor]
    assert len(selected) == 1
    assert math.fsum([summary["remainder"], *(factor["contribution"] for factor in selected)]) == pytest.approx(math.fsum(contributions.values()))
    assert math.fsum(factor["contribution"] for factor in summary["factors"]) == pytest.approx(math.fsum(contributions.values()))


@pytest.mark.parametrize("mapping", ["values", "contributions"])
def test_reject_missing_extra_and_nonfinite_feature_alignment(mapping):
    values, contributions = inputs()
    for replacement in ({"age_hours": 1}, {**values, "outcome": 1}, {**values, "age_hours": float("nan")}, {**values, "age_hours": "1"}):
        arguments = {"values": values, "contributions": contributions}
        arguments[mapping] = replacement
        with pytest.raises(ValueError):
            describe(**arguments, evidence_ref="snapshot")


def test_fallback_is_deterministic_plain_text():
    assert fallback("  Missing handoff\n at cutoff. ") == "Model explanation unavailable. Missing handoff at cutoff."
    assert fallback("") == "Model explanation unavailable. No SQL reason supplied."


def test_reject_inconsistent_milestone_and_empty_reference():
    values, contributions = inputs()
    with pytest.raises(ValueError):
        describe(values, contributions, " ")
    values["hours_since_handoff"] = 4
    with pytest.raises(ValueError, match="inconsistent"):
        describe(values, contributions, "snapshot")
