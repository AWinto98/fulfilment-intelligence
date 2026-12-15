import pytest

from fulfilment.ai.agent import Replay, investigate
from fulfilment.ai.tools import Tools
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Service


@pytest.fixture
def tools(tmp_path):
    path = tmp_path / "demo.sqlite"
    build_sqlite(path, demo)
    return Tools(Service(Database(path)), Selection(run_id="demo", cutoff="2018-05-01T09:00:00"),
                 sellers={"S1": "seller-a"})


def call(name, **args):
    return {"name": name, "arguments": args}


def test_multi_step(tools):
    turns = [{"calls": [call("get_high_risk_orders", limit=2)]},
             {"calls": [call("get_order_details", order="O1"), call("draft_escalation", orders=["O1"])]},
             {"cite": ["T3", "T2", "T1"]}]
    result = investigate(tools, Replay(turns), "Review first order")
    assert result.status == "ok" and result.rounds == 3 and result.draft
    assert result.findings[0].id == "T3.draft.O1"
    assert result.human_review_required and "order-001" not in result.model_dump_json()


def test_partial_and_missing(tools):
    result = investigate(tools, Replay([{"calls": [call("get_morning_summary"),
               call("get_seller_performance", seller="S9")]}]), "Morning and seller")
    assert result.status == "partial" and result.findings[0].id == "T1.morning.queue"
    assert any("missing" in msg for msg in result.limitations)


@pytest.mark.parametrize("bad", [
    {"calls": [call("unlisted")]}, {"cite": ["T2"]}, {"cite": ["T1"], "text": "invented"},
    {"calls": [call("get_morning_summary", run_id="other")]},
    {"calls": [call("get_morning_summary")]},
])
def test_reject_untrusted_proposals(tools, bad):
    result = investigate(tools, Replay([{"calls": [call("get_morning_summary")]}, bad]), "Check")
    assert result.status == "partial" and len(result.calls) == 1
    assert result.findings and "invented" not in result.model_dump_json()


def test_total_call_limit(tools):
    first = [call("simulate_capacity", capacity=i) for i in range(1, 7)]
    result = investigate(tools, Replay([{"calls": first}, {"calls": [call("get_morning_summary")]}]), "Test")
    assert len(result.calls) == 6 and result.status == "partial"


def test_round_limit(tools):
    turns = [{"calls": [call("simulate_capacity", capacity=i)]} for i in range(1, 5)]
    result = investigate(tools, Replay(turns), "Test")
    assert result.rounds == len(result.calls) == 3 and result.status == "partial"


def test_follow_up_subject_binding(tools):
    from fulfilment.ai.memory import Session

    session = Session()
    question = "What about that order?"
    clarify = investigate(tools, Replay([]), question, session=session, follow_up="order")
    assert clarify.status == "clarify" and clarify.rounds == 0
    turns = [{"calls": [call("get_order_details", order="O1")]}, {"cite": ["T1"]}]
    assert investigate(tools, Replay(turns), question, session=session, order="O1").status == "ok"
    result = investigate(tools, Replay(turns), question, session=session, follow_up="order")
    assert result.status == "ok" and result.findings[0].id.startswith("T1.O1.")
    wrong = Replay([{"calls": [call("get_order_details", order="O2")]}])
    result = investigate(tools, wrong, question, session=session, follow_up="order")
    assert result.status == "partial" and result.calls == []
