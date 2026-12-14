import logging
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from fulfilment.api.database import Database
from fulfilment.api.main import create_app
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Service

DAY = {"run_id": "demo", "cutoff": "2018-05-01T09:00:00"}
EMPTY = dict(DAY, cutoff="2018-05-02T09:00:00")


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "demo.sqlite"
    build_sqlite(path, demo)
    return path


@pytest.fixture
def client(path):
    with TestClient(create_app(Service(Database(path)))) as c:
        yield c


def test_discovery_and_probes(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    assert client.get("/v1/runs").json()[0]["run_id"] == "demo"
    assert client.get("/v1/mornings", params={"run_id": "demo", "limit": 1, "offset": 1}).json() == [
        {**EMPTY, "eligible": 0}]
    assert client.get("/v1/summary", params=DAY).json() == {
        **DAY, "strategy": "deadline", "capacity": 100, "baseline_capacity": 100, "eligible": 120,
        "selected": 100, "scenario": False}
    api = client.get("/openapi.json").json()
    assert len(api["paths"]) == 10
    assert all(list(methods) == ["get"] for methods in api["paths"].values())
    assert client.post("/v1/queue", json={}).status_code == 405
    assert client.get("/v1/outcomes").status_code == 404


@pytest.mark.parametrize("strategy", ["deadline", "milestone"])
def test_full_rank_pagination_and_membership(client, path, strategy):
    orders = []
    for offset in range(0, 140, 17):
        response = client.get("/v1/queue", params=dict(DAY, strategy=strategy, offset=offset,
                                                       capacity=500, limit=17)).json()
        assert response["scenario"] and response["selected"] == response["eligible"] == 120
        orders.extend(response["orders"])
    assert [o["rank"] for o in orders] == list(range(1, 121))
    assert len({o["order_id"] for o in orders}) == 120
    with sqlite3.connect(path) as db:
        sql = db.execute("SELECT order_id,rank,reason FROM rankings WHERE strategy=? ORDER BY rank",
                         (strategy,)).fetchall()
    assert [(o["order_id"], o["rank"], o["reason"]) for o in orders] == sql
    canonical = client.get("/v1/queue", params=dict(DAY, strategy=strategy, limit=100)).json()
    assert canonical["orders"] == orders[:100] and not canonical["scenario"]
    assert client.get("/v1/queue", params=dict(DAY, offset=100)).json()["orders"] == []


def test_comparison_and_empty_day(client):
    for capacity, overlap in [(1, 0), (100, 80), (120, 120), (500, 120)]:
        result = client.get("/v1/capacity-comparison", params=dict(DAY, capacity=capacity)).json()
        assert result["shared_orders"] == overlap
        assert result["selected_per_strategy"] == min(120, capacity)
        assert result["deadline_only"] == result["milestone_only"] == min(120, capacity) - overlap
        assert result["scenario"] == (capacity != 100)
    empty = client.get("/v1/queue", params=EMPTY).json()
    assert empty["orders"] == [] and empty["eligible"] == empty["selected"] == 0
    assert client.get("/v1/capacity-comparison", params=EMPTY).json()["shared_orders"] == 0


@pytest.mark.parametrize(("changes", "status"), [
    ({"capacity": 0}, 422), ({"capacity": 501}, 422), ({"capacity": "1.1"}, 422),
    ({"strategy": "model"}, 422), ({"strategy": "deadline' OR 1=1"}, 422),
    ({"run_id": "absent"}, 404), ({"run_id": "bad'run"}, 422), ({"limit": 101}, 422),
    ({"offset": -1}, 422), ({"limit": 0}, 422), ({"cutoff": "2018-05-01"}, 422),
    ({"cutoff": "2018-05-01T09:00:00Z"}, 422), ({"cutoff": "2018-02-30T09:00:00"}, 422),
    ({"cutoff": "2018-05-01T10:00:00"}, 404)])
def test_rejected(client, changes, status):
    response = client.get("/v1/queue", params={**DAY, **changes})
    assert response.status_code == status
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert set(response.json()) == {"code", "message", "request_id"}


def test_detail_seller_and_fallback(client):
    order = client.get("/v1/orders/order-101", params=DAY).json()
    assert order["rank"] == 101 and order["score_unit"] == "none"
    assert order["approved_at"] <= order["cutoff"] < order["deadline"]
    assert order["handoff_at"] is None and "handoff_at" in order["missing"]
    assert not {"received_at", "order_status", "target", "outcome", "delivered_at"} & set(order)
    assert client.get("/v1/orders/order-101", params=dict(DAY, strategy="milestone")).json()["rank"] == 41
    supported = client.get("/v1/sellers/seller-a", params=DAY).json()
    assert supported["observed_deliveries"] == 30 and supported["late_share"] == .1
    sparse = client.get("/v1/sellers/seller-b", params=DAY).json()
    assert sparse["late_share"] is None and sparse["missing_reason"]
    exp = client.get("/v1/orders/order-101/explanation", params=DAY).json()
    assert exp["status"] == "unavailable" and order["reason"] in exp["text"] and exp["factors"] == []
    for sub in ["orders/order-101", "orders/order-101/explanation", "sellers/seller-a"]:
        assert client.get("/v1/" + sub, params=EMPTY).status_code == 404


def test_no_cross_run_explanation(path):
    lookup = SimpleNamespace(expected=SimpleNamespace(run_id="other", source="synthetic", feature_hash="demo-v1"))
    app = create_app(Service(Database(path), lookup))
    with TestClient(app) as client:
        result = client.get("/v1/orders/order-001/explanation", params=DAY)
        assert result.json()["status"] == "unavailable"


def test_read_only_no_artifact_creation(path, tmp_path):
    with Database(path).read() as db, pytest.raises(sqlite3.OperationalError):
        db.conn.execute("DELETE FROM rankings")
    missing = tmp_path / "secret.sqlite"
    with TestClient(create_app(Service(Database(missing)))) as client:
        assert client.get("/health").status_code == 200
        for url in ["/ready", "/v1/runs", "/v1/queue"]:
            response = client.get(url, params=DAY)
            assert response.status_code == 503 and "secret" not in response.text
    assert not missing.exists()


def test_request_metadata_and_redaction(client, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.fulfilment")
    response = client.get("/v1/orders/private-order", params=DAY, headers={"X-Request-ID": "untrusted"})
    assert response.status_code == 404
    assert response.headers["Server-Timing"].startswith("app;dur=")
    assert response.headers["Cache-Control"] == "no-store"
    logs = [r.getMessage() for r in caplog.records if r.name == "uvicorn.error.fulfilment"]
    assert logs and response.headers["X-Request-ID"] in logs[0]
    assert all("private-order" not in line and "untrusted" not in line and "demo" not in line for line in logs)


def test_sqlite_rejects_future_events(path):
    with sqlite3.connect(path) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE candidates SET handoff_at='2020-01-01 00:00:00'")


def test_failed_import_never_replaces_existing(path, tmp_path):
    with pytest.raises(FileExistsError):
        build_sqlite(path, demo)
    failed = tmp_path / "failed.sqlite"
    with pytest.raises(sqlite3.IntegrityError):
        build_sqlite(failed, lambda db: (demo(db), demo(db)))
    assert not failed.exists()


def test_conflicting_history_never_displays_partial_evidence(client, path):
    with sqlite3.connect(path) as db:
        db.execute("UPDATE candidates SET seller_n=45 WHERE order_id='order-101'")
    response = client.get("/v1/sellers/seller-a", params=DAY)
    assert response.status_code == 503
    assert "seller" not in response.text


def test_explanation_version_and_identity(path):
    import json
    from pathlib import Path

    data = json.loads(Path("reports/examples/explanations.json").read_text())[0]
    data.update(order_id="order-001", cutoff=DAY["cutoff"], deadline="2018-05-04T00:00:00")
    data["version"].update(run_id="demo", source="synthetic", feature_hash="demo-v1")
    lookup = SimpleNamespace(expected=SimpleNamespace(**data["version"]), get=lambda *args: data)
    with TestClient(create_app(Service(Database(path), lookup))) as client:
        def status():
            return client.get("/v1/orders/order-001/explanation", params=DAY).json()["status"]
        assert status() == "unavailable"
        ref = "demo/2018-05-01T09%3A00%3A00/order-001"
        for factor in [*data["factors"], data["increasing"], data["decreasing"]]:
            factor["evidence_ref"] = ref
        assert status() == "available"
        for factor in [data["factors"][0], data["increasing"], data["decreasing"]]:
            factor["evidence_ref"] = "other"
            assert status() == "unavailable"
            factor["evidence_ref"] = ref
        data["version"]["model_sha256"] = "stale"
        assert status() == "unavailable"
        data["version"]["model_sha256"] = lookup.expected.model_sha256
        data["cutoff"] = "2019-01-01T09:00:00"
        assert status() == "unavailable"
        data.clear()
        assert status() == "unavailable"


def test_identical_ids_in_two_runs_stay_separate(client, path):
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO runs VALUES ('second', 'other', 'other', 100, 'daily')")
        db.execute("INSERT INTO mornings VALUES ('second', '2018-05-01 09:00:00', 1)")
        db.execute("""INSERT INTO candidates SELECT 'second', cutoff, order_id, deadline, age_hours,
                      remaining_hours, approved_at, handoff_at, milestone, ambiguous, seller_count,
                      seller_id, 47, .19, market_rate, 'Another action'
                      FROM candidates WHERE run_id='demo' AND order_id='order-101'""")
        db.execute("""INSERT INTO rankings SELECT 'second', cutoff, strategy, 1, order_id, score, 'Other reason'
                      FROM rankings WHERE run_id='demo' AND order_id='order-101'""")
    other = dict(DAY, run_id="second")
    for query, count, n in [(DAY, 120, 30), (other, 1, 47)]:
        assert client.get("/v1/queue", params=query).json()["eligible"] == count
        assert client.get("/v1/sellers/seller-a", params=query).json()["observed_deliveries"] == n
        detail = client.get("/v1/orders/order-101", params=query).json()
        assert (detail["action"] == "Another action") == (count == 1)
        comparison = client.get("/v1/capacity-comparison", params=query).json()
        assert comparison["shared_orders"] == (1 if count == 1 else 80)
