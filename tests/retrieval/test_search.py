from dataclasses import replace
from datetime import date
from math import isclose

import pytest

from fulfilment.retrieval.corpus import load_sections
from fulfilment.retrieval.search import DIMENSIONS, Index, embed


DAY = date(2018, 4, 1)


@pytest.fixture
def index():
    return Index(load_sections())


@pytest.mark.parametrize("mode", ["lexical", "vector"])
@pytest.mark.parametrize(("query", "policy"), [
    ("dispatch without a recorded handoff", "dispatch"),
    ("which policy applies in transit?", "carrier"),
    ("carrier handoff is unclear", "ambiguous"),
])
def test_specific_query_retrieves_one_applicable_policy(index, query, policy, mode):
    results = index.search(query, DAY, corpus="demo", mode=mode)

    assert [section.policy_id for section in results] == [policy]


@pytest.mark.parametrize(("query", "policy"), [
    ("the seller says it has not shipped yet", "dispatch"),
    ("the parcel was picked up by the carrier", "carrier"),
    ("the records are contradictory about the hand-off", "ambiguous"),
])
def test_vector_recovers_policy_paraphrases(index, query, policy):
    results = index.search(query, DAY, corpus="demo")

    assert [section.policy_id for section in results] == [policy]
    assert index.search(query, DAY, corpus="demo", mode="lexical") == ()


@pytest.mark.parametrize("mode", ["lexical", "vector"])
@pytest.mark.parametrize("query", [
    "", "What should I do with a late order?", "Approval", "Are there no discounts?",
    "What is the weather forecast for next week?",
])
def test_weak_matches_abstain(index, query, mode):
    assert index.search(query, DAY, corpus="demo", mode=mode) == ()


@pytest.mark.parametrize("mode", ["lexical", "vector"])
def test_effective_start_and_exclusive_end(index, mode):
    def versions(day):
        return tuple(s.version for s in index.search("dispatch", day, corpus="demo", mode=mode))

    assert versions(date(2016, 12, 31)) == ()
    assert versions(date(2017, 1, 1)) == ("1",)
    assert versions(date(2018, 3, 31)) == ("1",)
    assert versions(DAY) == ("2",)


@pytest.mark.parametrize("mode", ["lexical", "vector"])
def test_scope_filters_before_relevance_limit_and_ties_are_stable(index, mode):
    active = index.search("dispatch", DAY, corpus="demo")[0]
    allowed = [replace(active, section=str(number), priority=priority)
               for number, priority in [(4, 1), (3, 5), (2, 5), (1, 3)]]
    excluded = [
        replace(active, corpus="other", priority=100),
        replace(active, start=date(2019, 1, 1), priority=100),
        replace(active, start=date(2017, 1, 1), end=DAY, priority=100),
    ]
    sections = excluded + allowed
    expected = (allowed[2], allowed[1], allowed[3])

    assert Index(sections).search("dispatch", DAY, corpus="demo", mode=mode) == expected
    assert Index(reversed(sections)).search("dispatch", DAY, corpus="demo", mode=mode) == expected
    assert Index(sections).search("dispatch", DAY, corpus="unknown", mode=mode) == ()


def test_embedding_is_normalized_and_uses_indexed_heading_and_text(index):
    section = index.sections[0]
    vector = index.vector(section)

    assert len(vector) == DIMENSIONS
    assert isclose(sum(value * value for value in vector), 1.0)
    assert vector == embed(f"{section.heading}\n{section.text}")
    assert vector == Index(load_sections()).vector(section)
    assert vector != index.vector(replace(section, heading="Ambiguous handoff"))
    assert not any(embed("What should I do?"))


def test_index_snapshots_input(index):
    sections = list(index.sections)
    snapshot = Index(sections)
    sections.clear()

    assert snapshot.sections == index.sections
    assert snapshot.search("dispatch", DAY, corpus="demo") == index.search(
        "dispatch", DAY, corpus="demo"
    )


def test_labelled_development_queries(index):
    import json
    from pathlib import Path

    cases = json.loads((Path(__file__).parents[1] / "fixtures/policy_queries.json").read_text())
    for day, query, target in cases:
        for mode in ("lexical", "vector"):
            hits = index.search(query, date.fromisoformat(day), corpus="demo", mode=mode)
            if target is None:
                assert not hits, query
            elif mode == "vector" or hits:
                assert hits and hits[0].evidence_id.startswith(f"demo.{target}."), query
