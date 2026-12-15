"""Memory checks use only application scope; touching a service is an error."""
import pytest

from fulfilment.ai.memory import Clarify, Session
from fulfilment.ai.tools import Tools
from fulfilment.api.contracts import Selection


class NoReads:
    def __getattr__(self, name):
        raise AssertionError(f"Unexpected service read: {name}")


@pytest.fixture
def tools():
    return Tools(NoReads(), Selection(run_id="demo", cutoff="2018-05-01T09:00:00"),
                 sellers={"S1": "seller-a", "S2": "seller-b"})


def test_explicit_selection_and_separate_callers(tools):
    first, second = Session(), Session()
    assert first.resolve(tools) == {}
    assert first.resolve(tools, order="O1", seller="S1") == {"order": "O1", "seller": "S1"}
    assert first.resolve(tools, follow_up="order") == {"order": "O1"}
    assert first.resolve(tools, follow_up="seller") == {"seller": "S1"}
    assert second.resolve(tools, order="O2") == {"order": "O2"}
    assert first.resolve(tools, follow_up="order") == {"order": "O1"}
    with pytest.raises(Clarify):
        second.resolve(tools, follow_up="seller")


@pytest.mark.parametrize("args", [
    {"order": "O0"}, {"order": "O01"}, {"order": "O101"}, {"order": "O1000"},
    {"order": "O1 or O2"}, {"order": "order-id"}, {"order": ["O1", "O2"]},
    {"order": 1}, {"seller": "S0"}, {"seller": "S3"}, {"seller": "seller-a"},
    {"seller": "S1 and S2"}, {"follow_up": "them"}, {"follow_up": True},
])
def test_invalid_and_ambiguous_references_are_not_remembered(tools, args):
    session = Session()
    session.resolve(tools, order="O1", seller="S1")
    with pytest.raises(Clarify):
        session.resolve(tools, **args)
    assert session.resolve(tools, follow_up="order") == {"order": "O1"}
    assert session.resolve(tools, follow_up="seller") == {"seller": "S1"}


def test_validation_is_atomic(tools):
    session = Session()
    with pytest.raises(Clarify):
        session.resolve(tools, order="O1", seller="S3")
    with pytest.raises(Clarify):
        session.resolve(tools, follow_up="order")


@pytest.mark.parametrize("subject,alias,other", [("order", "O2", "seller"), ("seller", "S2", "order")])
def test_switching_subject_clears_unrelated_alias(tools, subject, alias, other):
    session = Session()
    session.resolve(tools, order="O1", seller="S1")
    assert session.resolve(tools, **{subject: alias}) == {subject: alias}
    with pytest.raises(Clarify):
        session.resolve(tools, follow_up=other)
    assert session.resolve(tools, follow_up=subject) == {subject: alias}


def test_same_selection_preserves_explicit_pair(tools):
    session = Session()
    session.resolve(tools, order="O1", seller="S1")
    assert session.resolve(tools, order="O1", follow_up="seller") == {"order": "O1", "seller": "S1"}


@pytest.mark.parametrize("field,value", [
    ("run_id", "other"), ("cutoff", "2018-05-02T09:00:00"),
    ("strategy", "milestone"), ("capacity", 50),
])
def test_every_selection_change_resets_memory(tools, field, value):
    session = Session()
    original = tools.selection
    session.resolve(tools, order="O1", seller="S1")
    tools.selection = Selection.model_validate({**original.model_dump(), field: value})
    with pytest.raises(Clarify):
        session.resolve(tools, follow_up="order")
    tools.selection = original
    with pytest.raises(Clarify):
        session.resolve(tools, follow_up="seller")


@pytest.mark.parametrize("change", ["allowed", "seller_mapping", "seller_added", "service"])
def test_application_scope_changes_reset_memory(tools, change):
    session = Session()
    session.resolve(tools, order="O1", seller="S1")
    if change == "allowed":
        tools.allowed = frozenset({"get_order_details"})
    elif change == "seller_mapping":
        tools.sellers["S1"] = "different-seller"
    elif change == "seller_added":
        tools.sellers["S3"] = "third-seller"
    else:
        tools.service = NoReads()
    for subject in ("order", "seller"):
        with pytest.raises(Clarify):
            session.resolve(tools, follow_up=subject)


def test_equivalent_tools_do_not_reset_memory(tools):
    session = Session()
    session.resolve(tools, order="O1")
    equivalent = Tools(tools.service, tools.selection, sellers=dict(tools.sellers), allowed=tools.allowed)
    assert session.resolve(equivalent, follow_up="order") == {"order": "O1"}


def test_monotonic_expiry_and_followups_do_not_refresh(tools):
    now = [100.0]
    session = Session(ttl_seconds=10, clock=lambda: now[0])
    session.resolve(tools, order="O1", seller="S1")
    now[0] = 109.999
    assert session.resolve(tools, follow_up="order") == {"order": "O1"}
    now[0] = 110
    for subject in ("order", "seller"):
        with pytest.raises(Clarify):
            session.resolve(tools, follow_up=subject)
    assert session.resolve(tools, order="O100", follow_up="order") == {"order": "O100"}


def test_refreshing_one_alias_does_not_extend_other_alias_lifetime(tools):
    now = [0]
    session = Session(ttl_seconds=10, clock=lambda: now[0])
    session.resolve(tools, order="O1", seller="S1")
    now[0] = 5
    session.resolve(tools, order="O1")
    now[0] = 10
    assert session.resolve(tools, follow_up="order") == {"order": "O1"}
    with pytest.raises(Clarify):
        session.resolve(tools, follow_up="seller")


@pytest.mark.parametrize("ttl", [0, -1, 3601, float("inf"), float("nan"), True, None, "10"])
def test_ttl_must_be_bounded(ttl):
    with pytest.raises(ValueError):
        Session(ttl_seconds=ttl)
