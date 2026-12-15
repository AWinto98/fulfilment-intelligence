import json
from collections import Counter
from datetime import date
from pathlib import Path

from fulfilment.retrieval.corpus import load_sections


def test_benchmark_questions_are_distinct_and_answerable_as_of_each_day():
    fixtures = Path(__file__).parents[1] / "fixtures"
    dev = json.loads((fixtures / "policy_queries.json").read_text())
    cases = json.loads((fixtures / "policy_benchmark.json").read_text())
    seen = {row[1].casefold() for row in dev}
    counts = Counter()
    for case in cases:
        question = case["question"].casefold()
        assert question and question not in seen
        seen.add(question)
        active = {f"{s.policy_id}.v{s.version}.{s.section}" for s in load_sections()
                  if s.active(date.fromisoformat(case["day"]))}
        labels = case["expected"]
        assert set(labels) <= active and len(labels) == len(set(labels)) <= 3
        counts[min(len(labels), 2)] += 1
    assert counts == {0: 6, 1: 9, 2: 9}
