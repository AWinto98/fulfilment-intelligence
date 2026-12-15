"""Synthetic model proposals captured during the Codex Luna development exercise."""
import json

import pytest

from fulfilment.ai.agent import Replay, investigate
from scripts.check_investigations import FIXTURE, synthetic_tools


@pytest.mark.parametrize("case", json.loads(FIXTURE.read_text()), ids=["seller", "capacity", "draft"])
def test_luna_replay(tmp_path, case):
    tools = synthetic_tools(tmp_path / "demo.sqlite")
    answer = investigate(tools, Replay(case["turns"]), case["question"])
    assert answer.status == "ok"
    assert answer.rounds == len(case["turns"]) <= 3
    assert answer.calls == case["sequence"]
    facts = {f.id: f.text for f in answer.findings}
    assert len(facts) == len(answer.findings)
    for key, expected in case["expected"].items():
        assert expected in facts[key]
    assert answer.draft == ("draft_escalation" in answer.calls)
    if answer.draft:
        assert answer.human_review_required and "Nothing was sent" in " ".join(answer.limitations)
