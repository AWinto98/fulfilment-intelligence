"""Supplemental conditional questions. Structured inputs are identical for every method."""
from datetime import date
import json

from .comparison import BUDGET, FIXTURES, LIMIT, answer


def transitions():
    return json.loads((FIXTURES / "policy_transitions.json").read_text())


def question(age, left):
    return (f"One seller, clear milestones, approval {age} hours ago, no recorded handoff, "
            f"{left} hours left. Does the seller dispatch check apply? If so, assuming an "
            "immediate carrier scan, how many hours until the in-transit update window opens?")


def solve(age, left, day, hits, trusted):
    """Return a sourced conditional answer or abstain when either rule is missing."""
    rules = {s.action: s for s in hits[:LIMIT]}
    seller = rules.get("seller_follow_up")
    carrier = rules.get("carrier_follow_up")
    if not seller or not carrier:
        return "Manual review.", ()
    sources = (seller, carrier)
    quotes = answer(sources, day, trusted)
    if age <= seller.after_hours or left > seller.within_hours:
        result = "Dispatch check ineligible."
    else:
        result = f"Wait {max(0, left - carrier.within_hours)} hours."
    text = f"{result}\n{quotes}"
    if len(text) > BUDGET or len(quotes.splitlines()) != 2:
        return "Manual review.", ()
    return text, sources


def evaluate_transitions(retrieve, sections):
    covered = correct = 0
    for case in transitions():
        day = date.fromisoformat(case["day"])
        age, left = case["age"], case["left"]
        hits = retrieve(question(age, left), day)
        text, sources = solve(age, left, day, hits, sections)
        expected = case["expected"]
        result = "Dispatch check ineligible." if expected is None else f"Wait {expected} hours."
        version = "1" if day < date(2018, 4, 1) else "2"
        ids = [f"dispatch.v{version}.1.1", "carrier.v1.2.1"]
        covered += bool(sources)
        correct += (text.splitlines()[0] == result and len(sources) == 2 and
                    all(f"[{key}] {s.text}" in text for key, s in zip(ids, sources)))
    return covered, correct
