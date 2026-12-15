import pytest

from fulfilment.ai.tools import REGISTRY, Tools
from fulfilment.api.contracts import Page, Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Service


@pytest.fixture
def tools(tmp_path):
    db = tmp_path / "tools.sqlite"
    build_sqlite(db, demo)
    return Tools(Service(Database(db)), Selection(run_id="demo", cutoff="2018-05-01T09:00:00"),
                 sellers={"S1": "seller-a"})


def test_registry(tools):
    assert len(REGISTRY) == 9
    assert "100 of 120" in tools.execute("get_morning_summary", {}).facts[0].text
    top = tools.execute("get_high_risk_orders", {"limit": 2})
    assert [f.id for f in top.facts] == ["queue.size", "queue.O1", "queue.O2"]
    assert "order-" not in top.model_dump_json()
    info = tools.execute("get_order_details", {"order": "O2"})
    assert "ranked 2" in info.facts[1].text
    assert tools.execute("get_risk_explanation", {"order": "O2"}).status == "missing"
    seller = tools.execute("get_seller_performance", {"seller": "S1"})
    assert "10.00%" in seller.facts[0].text and "seller-a" not in seller.model_dump_json()
    draft = tools.execute("draft_escalation", {"orders": ["O1", "O2"]})
    assert draft.draft and len(draft.facts) == 2 and "Nothing was sent" in draft.limitations[0]


def test_capacity_reconciles_original_ranks(tools):
    q = tools.selection
    before = tools.service.queue(q, Page(limit=100)).orders
    after = tools.service.queue(q.model_copy(update={"capacity": 50}), Page(limit=100)).orders
    result = tools.execute("simulate_capacity", {"capacity": 50})
    assert before[:50] == after
    assert "50 stay, 50 leave and 0 enter" in result.facts[0].text
    assert "share 0 orders" in result.facts[1].text
    assert tools.selection.capacity == 100


@pytest.mark.parametrize(("name", "args", "status"), [
    ("send", {}, "denied"), ("get_morning_summary", {"sql": "SELECT 1"}, "invalid"),
    ("get_order_details", {"order": "O101"}, "missing"),
    ("get_high_risk_orders", {"limit": 11}, "invalid"),
    ("get_seller_performance", {"seller": "S2"}, "missing"),
    ("get_order_details", {"order": "../private"}, "invalid"),
    ("simulate_capacity", {"capacity": True}, "invalid"),
    ("draft_escalation", {"orders": ["O1", "O1"]}, "invalid"),
    ("compare_time_periods", {"seller": "S1", "earlier": "2019-01-01"}, "invalid"),
    ("compare_time_periods", {"seller": "S1", "earlier": "2018-04-01"}, "missing"),
])
def test_closed_inputs(tools, name, args, status):
    assert tools.execute(name, args).status == status
