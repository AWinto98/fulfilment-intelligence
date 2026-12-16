"""Local gateway tests use real typed API responses and offline investigation tools."""
from io import BytesIO
import sqlite3
from urllib.error import HTTPError
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from app import backend, web
from fulfilment.api.database import Database
from fulfilment.api.main import create_app as create_api
from fulfilment.api.prepare import build_sqlite
from fulfilment.api.service import Service
from scripts.check_investigations import populate


ORIGIN = "http://127.0.0.1:8502"


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_PORT", "8011")
    monkeypatch.setenv("HISTORY_PORT", "8012")
    monkeypatch.setenv("FULFILMENT_TRACE", "off")
    inputs = {}
    for port in (8011, 8012):
        path = tmp_path / f"{port}.sqlite"
        build_sqlite(path, populate)
        if port == 8012:
            with sqlite3.connect(path) as connection:
                connection.execute("UPDATE runs SET source = ?", ("e" * 64,))
                connection.execute("INSERT INTO runs VALUES ('later', ?, 'demo-v1', 100, 'daily')", ("a"*64,))
                connection.execute("INSERT INTO mornings VALUES ('later', '2018-06-02 09:00:00', 0)")
        inputs[port] = TestClient(create_api(Service(Database(path))))

    class Transport:
        def open(self, url, *, timeout):
            address = urlsplit(url)
            assert address.hostname == "127.0.0.1" and timeout == 3
            response = inputs[address.port].get(f"{address.path}?{address.query}")
            if response.status_code != 200:
                raise HTTPError(url, response.status_code, "", response.headers, BytesIO(response.content))
            return BytesIO(response.content)

    monkeypatch.setattr(backend, "build_opener", lambda *_handlers: Transport())
    with TestClient(web.create_app(), base_url=ORIGIN) as client:
        yield client


def post(client, **fields):
    return client.post("/workspace", json={"mode": "demo"} | fields, headers={"Origin": ORIGIN})


def test_snapshot_and_typed_results_are_stateless(gateway):
    snapshot = post(gateway).json()
    assert snapshot["source"] == "Synthetic demo"
    assert snapshot["available_modes"] == ["demo", "history"]
    assert snapshot["summary"]["eligible"] == 120
    assert snapshot["summary"]["selected"] == 100
    assert snapshot["comparison"]["shared_orders"] == 80
    assert len(snapshot["other"]) == 100
    assert snapshot["evaluation"]["C"]["success"] == [87, 90]
    assert snapshot["result"] is None
    assert "answers" not in snapshot and "history" not in snapshot

    same_scope = {key: snapshot[key] for key in ("scope", "signature")}
    details = post(gateway, action="details", rank=1, **same_scope)
    assert details.status_code == 200, details.text
    assert details.json()["result"]["seller"]["observed_deliveries"] == 4
    brief = post(gateway, action="brief", **same_scope)
    assert brief.status_code == 200, brief.text
    assert brief.json()["result"]["findings"][0]["id"] == "morning.queue"
    assert post(gateway).json() == snapshot


def test_history_has_distinct_signature_and_wrong_source_is_rejected(gateway, monkeypatch):
    demo = post(gateway).json()
    history = post(gateway, mode="history").json()
    assert history["source"] == "Historical replay"
    assert history["signature"] != demo["signature"]
    assert post(gateway, mode="history", action="brief", scope=demo["scope"],
                signature=demo["signature"]).status_code == 409
    monkeypatch.setenv("DEMO_PORT", "8012")
    monkeypatch.setenv("HISTORY_PORT", "8011")
    with TestClient(web.create_app(), base_url=ORIGIN) as swapped:
        for mode in ("demo", "history"):
            result = post(swapped, mode=mode)
            assert result.status_code == 503
            assert "different dataset mode" in result.json()["detail"]


def test_action_rejects_stale_and_invalid_references(gateway, monkeypatch):
    def unexpected(*_args, **_kwargs):
        pytest.fail("Invalid input reached the evidence tool")

    monkeypatch.setattr(backend.Client, "action", unexpected)
    snapshot = post(gateway).json()
    scope, signature = snapshot["scope"], snapshot["signature"]
    assert post(gateway, action="details", rank=1).status_code == 409
    assert post(gateway, action="details", rank=1, scope=scope,
                signature="0" * 64).status_code == 409
    assert post(gateway, action="details", rank=1, scope=scope | {"capacity": 50},
                signature=signature).status_code == 409
    assert post(gateway, action="details", rank=1, scope=scope | {"run_id": "missing"},
                signature=signature).status_code == 409
    for fields in ({}, {"rank": 101}, {"rank": True}, {"rank": 1, "earlier": "2018-05-01"}):
        result = post(gateway, action="details", scope=scope, signature=signature, **fields)
        assert result.status_code == 422
    for updates in ({"cutoff": "2018-05-03T09:00:00"}, {"cutoff": 0}, {"capacity": True}):
        assert post(gateway, scope=scope | updates).status_code == 422


def test_mid_action_snapshot_change_discards_result(gateway, monkeypatch):
    snapshot = post(gateway).json()
    original_snapshot = backend.Client.snapshot
    loaded = False

    def changed(self, scope):
        nonlocal loaded
        result = original_snapshot(self, scope)
        if loaded:
            result["orders"][0]["reason"] = "Updated underlying snapshot"
        loaded = True
        return result

    monkeypatch.setattr(backend.Client, "snapshot", changed)
    result = post(gateway, action="details", rank=1, scope=snapshot["scope"], signature=snapshot["signature"])
    assert result.status_code == 409
    assert "result" not in result.json()


def test_same_origin_and_no_store(gateway):
    for headers in ({}, {"Origin": "http://localhost:8502"}, {"Origin": "http://127.0.0.1:8011"}):
        result = gateway.post("/workspace", json={"mode": "demo"}, headers=headers)
        assert result.status_code == 403
        assert result.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in result.headers
    wrong_host = gateway.get("/openapi.json", headers={"Host": "127.0.0.1.attacker.invalid:8502"})
    assert wrong_host.status_code == 400
    assert wrong_host.headers["cache-control"] == "no-store"
    schema = gateway.get("/openapi.json")
    assert schema.headers["cache-control"] == "no-store"
    assert schema.json()["paths"]["/workspace"]["post"]["operationId"] == "workspace"
    other_loopback_name = "http://localhost:8502"
    assert gateway.post(f"{other_loopback_name}/workspace", json={"mode": "demo"},
                        headers={"Origin": other_loopback_name}).status_code == 200


def test_failures_are_sanitized(gateway, monkeypatch):
    result = post(gateway, private="private prompt")
    assert result.status_code == 422 and "private prompt" not in result.text

    def unavailable(_self):
        raise backend.Unavailable("private upstream details")

    monkeypatch.setattr(backend.Client, "runs", unavailable)
    result = post(gateway)
    assert result.status_code == 503 and "private upstream details" not in result.text
    assert result.headers["cache-control"] == "no-store"


def test_static_mount_and_disabled_mode(gateway, monkeypatch, tmp_path):
    monkeypatch.delenv("HISTORY_PORT")
    monkeypatch.setattr(web, "DIST", tmp_path)
    (tmp_path / "index.html").write_text("<!doctype html><title>Local workspace</title>")
    with TestClient(web.create_app(), base_url=ORIGIN) as client:
        index = client.get("/")
        assert index.status_code == 200 and "Local workspace" in index.text
        assert index.headers["cache-control"] == "no-store"
        assert post(client).json()["available_modes"] == ["demo"]
        assert post(client, mode="history").status_code == 503


def test_switch_run_normalizes_only_the_morning_for_new_coverage(gateway):
    initial = post(gateway, mode="history").json()
    scope = initial["scope"] | {"run_id": "later", "capacity": 50}
    assert post(gateway, mode="history", scope=scope).status_code == 422
    changed = post(gateway, mode="history", scope=scope, switch_run=True).json()
    assert changed["scope"] == scope | {"cutoff": "2018-06-02T09:00:00"}
    assert post(gateway, mode="history", scope=scope, switch_run=True,
                signature=changed["signature"], action="brief").status_code == 409
    assert post(gateway, mode="history", scope=scope | {"run_id": "missing"}, switch_run=True).status_code == 422
