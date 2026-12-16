from unittest.mock import Mock

import pytest

from app.state import build, evaluation


@pytest.fixture
def loaded():
    client = Mock()
    client.runs.return_value = [dict(run_id="demo", source="synthetic")]
    client.mornings.return_value = [dict(cutoff=f"2018-05-0{i}T09:00:00") for i in (1, 2)]
    client.snapshot.return_value = dict(orders=[dict(order_id="example")])
    client.action.return_value = dict(findings=[], draft=True)
    session = {}
    data = build(client, session, {})
    return client, session, dict(origin=data["scope"], ui=dict(page="Copilot", rank=1), action="draft")


@pytest.mark.parametrize("changes", [dict(cutoff="2018-05-02T09:00:00"), dict(capacity=50),
                                     dict(strategy="milestone")])
def test_session_change_clears_evidence_and_rejects_stale_action(loaded, changes):
    client, session, event = loaded
    assert build(client, session, event)["history"][0]["result"]["draft"]
    assert build(client, session, {})["history"]
    assert not build(client, session, event | dict(changes=changes))["history"]
    assert not build(client, session, event)["history"]
    client.action.assert_called_once()


def test_dataset_replacement_invalidates_same_scope(loaded):
    client, session, event = loaded
    build(client, session, event)
    client.snapshot.return_value["orders"][0]["order_id"] = "changed"
    assert not build(client, session, event)["history"]
    client.action.assert_called_once()


@pytest.mark.parametrize("rank", [None, 0, 2, True, "1"])
def test_bad_subject_never_drafts_for_first_order(loaded, rank):
    client, session, event = loaded
    event["ui"]["rank"] = rank
    assert not build(client, session, event)["history"]
    client.action.assert_not_called()


@pytest.mark.parametrize("field", ["runs", "mornings"])
def test_empty_source_clears_prior_results(loaded, field):
    client, session, event = loaded
    build(client, session, event)
    getattr(client, field).return_value = []
    assert "error" in build(client, session, {})
    assert not session


def test_benchmark_requires_verified_source(tmp_path, monkeypatch):
    assert evaluation()["C"]["success"] == [87, 90]
    report = tmp_path / "evaluation.json"
    monkeypatch.setattr("app.state.REPORT", report)
    assert evaluation() is None
    report.write_text("{}")
    assert evaluation() is None


def test_demo_refuses_other_sources(loaded):
    client, session, event = loaded
    client.runs.return_value = [dict(run_id="private", source="historical")]
    assert 'error' in build(client, session, event, synthetic_only=True)
    assert not session
    client.action.assert_not_called()
