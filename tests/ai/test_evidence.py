from datetime import datetime
from types import SimpleNamespace
from urllib.parse import quote
import sqlite3

import pytest

from fulfilment.ai.evidence import packet as build_packet
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Missing, Service

DAY = "2018-05-01T09:00:00"
SELECTED = Selection(run_id="demo", cutoff=datetime.fromisoformat(DAY))


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "demo.sqlite"
    build_sqlite(path, demo)
    return path


@pytest.fixture
def service(path):
    return Service(Database(path))


def facts(packet):
    texts = {fact.id: fact.text for fact in packet.facts}
    assert len(texts) == len(packet.facts)
    return texts


def test_morning_queue_and_capacity(service):
    selection = Selection(run_id="demo", cutoff=SELECTED.cutoff, strategy="milestone", capacity=50)
    packet = build_packet(service, selection)
    assert (packet.kind, packet.cutoff, packet.strategy, packet.action) == (
        "morning", SELECTED.cutoff, "milestone", "review_queue",
    )
    text = facts(packet)
    assert packet.facts[0].id == "morning.queue"
    assert "50 of 120 eligible orders" in text["morning.queue"]
    assert "original run used 100 slots" in text["morning.queue"]
    assert "share 0 orders" in text["morning.comparison"]
    assert "queue membership only" in " ".join(packet.limitations)
    assert "demo" not in packet.model_dump_json()


def test_empty_morning_and_unknown_order(service):
    selection = Selection(run_id="demo", cutoff=datetime.fromisoformat("2018-05-02T09:00:00"))
    packet = build_packet(service, selection)
    assert "No orders were eligible" in facts(packet)["morning.queue"]
    assert "selects 0 orders" in facts(packet)["morning.comparison"]
    with pytest.raises(Missing, match="order"):
        build_packet(service, selection, "order-001")


def test_order_outside_capacity_with_supported_seller_and_missing_scan(service):
    packet = build_packet(service, SELECTED, "order-101")
    assert packet.kind == "order"
    assert packet.action == "seller_follow_up"
    assert packet.facts[0].id == "order.routing"
    text = facts(packet)
    assert "ranked 101" in text["order.priority"]
    assert "outside the requested top 100 slots" in text["order.priority"]
    assert "2018-05-04 00:00:00" in text["order.deadline"]
    assert "63 hours" in text["order.deadline"]
    assert "No carrier handoff was recorded" in text["order.handoff"]
    assert "30 observed deliveries" in text["order.seller"]
    assert "1 linked seller." in text["order.seller"]
    assert "10.00%" in text["order.seller"] and "8.00%" in text["order.seller"]
    assert packet.model_version is None and "model.score" not in text
    limitations = " ".join(packet.limitations)
    assert "uncertain" in limitations
    assert "cannot determine the cause" in limitations
    assert "model explanation is unavailable" in limitations
    wire = packet.model_dump_json()
    for private in ["order-101", "demo", "seller-a", "Earliest deadline", "synthetic"]:
        assert private not in wire


def test_milestone_points_and_sparse_seller(service):
    selection = Selection(run_id="demo", cutoff=SELECTED.cutoff, strategy="milestone", capacity=75)
    packet = build_packet(service, selection, "order-001")
    text = facts(packet)
    assert "ranked 61" in text["order.priority"]
    assert "within the requested top 75 slots" in text["order.priority"]
    assert "0 points" in text["order.priority"]
    assert "4 observed deliveries" in text["order.seller"]
    assert "Fewer than 20 deliveries" in text["order.seller"]
    assert "market fallback" in text["order.seller"]


APPROVED = "2018-05-01 07:00:00"
HANDOFF = "2018-05-01 08:00:00"


@pytest.mark.parametrize(("action", "expected", "ambiguous", "count", "approval", "handoff"), [
    ("Uncertain milestone evidence; manual review", "manual_review", 1, 1, None, HANDOFF),
    ("Missing seller association; manual review", "manual_review", 0, 0, APPROVED, None),
    ("Multiple sellers with order-level milestones; manual review", "manual_review", 0, 2, APPROVED, None),
    ("No approval recorded by cutoff; manual review", "manual_review", 0, 1, None, None),
    ("Recorded carrier handoff; carrier follow-up", "carrier_follow_up", 0, 1, APPROVED, HANDOFF),
    ("Approved with no recorded carrier handoff; seller follow-up", "seller_follow_up", 0, 1, APPROVED, None),
])
def test_frozen_sql_routing_allowlist(path, service, action, expected, ambiguous, count, approval, handoff):
    with sqlite3.connect(path) as db:
        db.execute("""UPDATE candidates SET action=?, ambiguous=?, seller_count=?, seller_id=?,
                      approved_at=?, handoff_at=? WHERE order_id='order-001'""",
                   (action, ambiguous, count, "seller-b" if count else None, approval, handoff))
    assert build_packet(service, SELECTED, "order-001").action == expected


def test_stale_action_fails_closed(path, service):
    with sqlite3.connect(path) as db:
        db.execute("UPDATE candidates SET action='Recorded carrier handoff; carrier follow-up'")
    with pytest.raises(RuntimeError, match="Inconsistent operational routing"):
        build_packet(service, SELECTED, "order-001")


def test_unrecognized_action_fails_closed(path, service):
    with sqlite3.connect(path) as db:
        db.execute("UPDATE candidates SET action='private-action' WHERE order_id='order-001'")
    with pytest.raises(RuntimeError, match="^Unknown operational routing action$"):
        build_packet(service, SELECTED, "order-001")


def test_available_model_uses_verified_version_and_projects_fixed_factor_labels(path):
    order_id = "order-001"
    ref = "/".join(quote(part, safe="") for part in (SELECTED.run_id, DAY, order_id))
    increasing = dict(feature="remaining_hours", value={"remaining_hours": 63.0}, direction="increases",
                      contribution=0.75, unit="log_odds", evidence_ref=ref,
                      description="Private carrier contact information belongs here.")
    decreasing = dict(increasing, feature="age_hours", value={"age_hours": 12.0},
                      contribution=-0.25, direction="decreases")
    version = dict(run_id="demo", source="synthetic", feature_hash="demo-v1", schema="a" * 64,
                   model_sha256="b" * 64, format="tree-v1")
    record = dict(status="available", cutoff=DAY, order_id=order_id, deadline="2018-05-04T00:00:00",
                  score=0.375, margin=-0.511, base_value=-1.011, calibrated=False,
                  unit="log_odds", version=version.copy(), factors=[increasing, decreasing],
                  increasing=increasing, decreasing=decreasing, remainder=0.0)
    service = Service(Database(path), SimpleNamespace(expected=SimpleNamespace(**version), get=lambda *_: record))
    packet = build_packet(service, SELECTED, order_id)
    text = facts(packet)
    assert packet.model_version.model_sha256 == "b" * 64
    assert packet.model_version.schema_digest == "a" * 64
    assert "0.375 on a 0–1 scale" in text["model.score"]
    assert text["model.increasing"] == "Time remaining increased the model output by 0.75 log-odds."
    assert text["model.decreasing"] == "Order age decreased the model output by 0.25 log-odds."
    dumped = packet.model_dump_json()
    for private in [order_id, ref, "synthetic", "demo-v1", "Private carrier contact"]:
        assert private not in dumped

    record["version"]["model_sha256"] = "c" * 64
    stale = build_packet(service, SELECTED, order_id)
    assert stale.model_version is None and "model.score" not in facts(stale)
