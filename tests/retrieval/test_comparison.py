from dataclasses import replace
from datetime import date
import json

import pytest

from fulfilment.retrieval.comparison import (
    BUDGET, FIXTURES, Case, Replay, answer, calibrate, cases, label, load_replay, measure, retriever,
)

DAY = date(2018, 4, 1)


@pytest.mark.parametrize("mode", ["dense", "graph"])
def test_inactive_section_cannot_influence_rank(mode):
    replay = load_replay()
    before = replay.rank([0, .45, .60, .3], DAY, mode, 0)
    replay.weights[1][0] = 1
    replay.weights[2][0] = 0
    assert replay.rank([1, .45, .60, .3], DAY, mode, 0) == before
    assert len(before) == 3 and all(s.active(DAY) for s in before)
    assert replay.rank([1] * 4, date(2016, 1, 1), mode, 0) == ()


def test_replay_rejects_changed_corpus_and_nonfinite_cosine():
    sections = load_replay().sections
    data = json.loads((FIXTURES / "policy_cosines.json").read_text())
    with pytest.raises(ValueError):
        Replay([replace(sections[0], text="Different"), *sections[1:]], data)
    data["similarities"][0][1] = float("nan")
    with pytest.raises(ValueError):
        Replay(sections, data)


def test_extra_missing_invented_and_expired_citations():
    sections = load_replay().sections
    old, seller, carrier, review = sections
    case = Case(DAY, "two procedures", frozenset([label(seller), label(carrier)]))
    hits = (seller, carrier)
    text = answer(hits, DAY, sections)
    assert len(text) <= BUDGET
    assert measure(case, hits, text, sections) == (1, 1, 2, 2)
    assert measure(case, hits, text.replace("72", "12"), sections) == (1, 0, 1, 2)
    assert measure(case, hits[:1], text, sections) == (0, 0, 1, 2)
    extra = (*hits, review)
    assert measure(case, extra, answer(extra, DAY, sections), sections) == (1, 0, 2, 3)
    with pytest.raises(ValueError):
        answer([old], DAY, sections)


def test_graph_propagates_only_positive_links():
    replay = load_replay()
    # A weak node can pass a threshold if its neighbours are sufficiently relevant.
    raw = [1.0, .4, .9, .9]
    assert len(replay.rank(raw, DAY, "dense", .45)) == 2
    assert len(replay.rank(raw, DAY, "graph", .45)) == 3
    replay.weights[1] = [-.5] * 4
    assert len(replay.rank(raw, DAY, "graph", .45)) == 2


@pytest.mark.parametrize("mode,cutoff,counts", [
    ("lexical", None, (1, 7, 1, 1)), ("vector", None, (6, 11, 12, 13)),
    ("dense", .54, (10, 10, 15, 23)), ("graph", .50, (13, 8, 21, 36)),
])
def test_frozen_results(mode, cutoff, counts):
    replay = load_replay()
    if cutoff:
        assert calibrate(replay, mode) == cutoff
    retrieve = retriever(mode, replay)
    rows = []
    for case in cases():
        hits = retrieve(case.question, case.day)
        text = answer(hits, case.day, replay.sections)
        rows.append(measure(case, hits, text, replay.sections))
    assert tuple(map(sum, zip(*rows))) == counts


@pytest.mark.parametrize("mode,score", [
    ("lexical", 0), ("vector", 0), ("dense", 6), ("graph", 6)
])
def test_conditional_lookups(mode, score):
    from fulfilment.retrieval.transitions import evaluate_transitions

    replay = load_replay()
    assert evaluate_transitions(retriever(mode, replay), replay.sections) == (score, score)


def test_both_sources_needed_and_effective_version_matters():
    from fulfilment.retrieval.transitions import solve

    sections = load_replay().sections
    old, seller, carrier, _ = sections
    for single in (seller, carrier):
        assert solve(80, 60, DAY, [single], sections) == ("Manual review.", ())
    assert solve(80, 60, DAY, [seller, carrier], sections)[0].startswith("Wait 12 hours.")
    assert solve(80, 60, date(2018, 3, 31), [old, carrier], sections)[0].startswith(
        "Dispatch check ineligible.")
    with pytest.raises(ValueError):
        solve(80, 60, DAY, [old, carrier], sections)
