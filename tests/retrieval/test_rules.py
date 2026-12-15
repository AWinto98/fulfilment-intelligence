from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from fulfilment.api.contracts import Order
from fulfilment.retrieval.corpus import load_sections
from fulfilment.retrieval.rules import assess

SECTIONS = load_sections()
OLD, DISPATCH, CARRIER, REVIEW = SECTIONS
NOW = datetime(2018, 4, 1, 9)


def snapshot(age=80, left=96, **changes):
    fields = dict(run_id="demo", strategy="deadline", cutoff=NOW, order_id="sample", rank=1,
                  score=0, score_unit="none", deadline=NOW + timedelta(hours=left),
                  age_hours=100, remaining_hours=left, approved_at=NOW - timedelta(hours=age),
                  handoff_at=None, milestone="Approved", ambiguous=False, seller_count=1,
                  seller_id="seller", missing={}, action="unused", reason="unused")
    return Order(**(fields | changes))


@pytest.mark.parametrize("age,left,expected", [
    (72, 96, False), (72.000001, 96, True), (80, 96.000001, False), (80, 95, True),
])
def test_strict_age_inclusive_deadline(age, left, expected):
    decision = assess(snapshot(age, left), (DISPATCH,), SECTIONS)
    assert (decision.action == "seller_follow_up") == expected
    assert decision.source == DISPATCH
    assert f"more than {DISPATCH.after_hours} hours" in decision.source.text


def test_version_and_content_identity():
    assert OLD.active(date(2018, 3, 31)) and not OLD.active(NOW.date())
    assert DISPATCH.active(NOW.date())
    assert replace(DISPATCH, text="Edited").evidence_id != DISPATCH.evidence_id
    for section in SECTIONS:
        if section.within_hours:
            assert f"at most {section.within_hours} hours" in section.text
        if section.after_hours:
            assert f"more than {section.after_hours} hours" in section.text


@pytest.mark.parametrize("changes", [
    {"age_hours": 3}, {"remaining_hours": 30}, {"seller_count": 2}, {"seller_id": None}, {"approved_at": None}, {"ambiguous": True},
    {"handoff_at": NOW}, {"handoff_at": NOW - timedelta(days=4)},
])
def test_wrong_evidence(changes):
    assert assess(snapshot(**changes), (DISPATCH,), SECTIONS).action == "manual_review"


def test_other_actions():
    for left, action in [(48, "carrier_follow_up"), (48.01, "manual_review")]:
        assert assess(snapshot(left=left, handoff_at=NOW), (CARRIER,), SECTIONS).action == action
    decision = assess(snapshot(ambiguous=True), (REVIEW,), SECTIONS)
    assert decision.action == "manual_review" and decision.source == REVIEW


def test_stale_conflicting_and_unverified_matches():
    amended = replace(DISPATCH, version="3", after_hours=20)
    for hits in [(DISPATCH, CARRIER), (), (OLD,), (amended,), (replace(DISPATCH, corpus="private"),)]:
        assert assess(snapshot(), hits, SECTIONS).source is None
    assert assess(snapshot(), (DISPATCH,), SECTIONS + (amended,)).source is None
