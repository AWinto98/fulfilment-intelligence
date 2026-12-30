"""Offline readiness and redacted process-local operational telemetry."""
import logging
import re

from fastapi.testclient import TestClient

from app import backend, web
from app.monitor import Monitor
from test_web import ORIGIN, gateway, post  # Reuse the synthetic typed API transport.


def test_ready_checks_snapshot_and_optional_evaluation(gateway, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "DIST", tmp_path)
    for name in ("index.html", "workspace.js", "workspace.css"):
        (tmp_path / name).write_text("synthetic frontend")
    response = gateway.get("/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready", "services": {"demo": "ready", "history": "ready"},
        "frontend": "ready", "optional": {"evaluation": "ready"}}
    assert response.headers["cache-control"] == "no-store"
    monkeypatch.setattr(web.state, "evaluation", lambda: None)
    assert gateway.get("/ready").json()["optional"] == {"evaluation": "unavailable"}
    assert gateway.get("/ready").status_code == 200
    (tmp_path / "workspace.js").unlink()
    assert gateway.get("/ready").status_code == 503


def test_ready_rejects_missing_service_and_private_upstream(gateway, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "DIST", tmp_path)
    for name in ("index.html", "workspace.js", "workspace.css"):
        (tmp_path / name).write_text("synthetic frontend")

    def unavailable(_self):
        raise backend.Unavailable("PRIVATE database connection and order")

    monkeypatch.setattr(backend.Client, "runs", unavailable)
    response = gateway.get("/ready")
    assert response.status_code == 503
    assert response.json()["services"] == {"demo": "unavailable", "history": "unavailable"}
    assert "PRIVATE" not in response.text


def test_ready_rejects_wrong_source(gateway, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "DIST", tmp_path)
    for name in ("index.html", "workspace.js", "workspace.css"):
        (tmp_path / name).write_text("synthetic frontend")
    monkeypatch.setenv("DEMO_PORT", "8012")
    with TestClient(web.create_app(), base_url=ORIGIN) as swapped:
        response = swapped.get("/ready")
        assert response.status_code == 503
        assert response.json()["services"] == {"demo": "unavailable", "history": "ready"}


def test_ready_requires_configured_services(monkeypatch, tmp_path):
    for name in web.PORTS.values():
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(web, "DIST", tmp_path)
    for name in ("index.html", "workspace.js", "workspace.css"):
        (tmp_path / name).write_text("synthetic frontend")
    with TestClient(web.create_app(), base_url=ORIGIN) as client:
        assert client.get("/ready").status_code == 503
        assert client.get("/ready").json()["services"] == {}


def test_request_metrics_ids_and_logs_are_redacted(gateway, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="uvicorn.error.gateway")
    snapshot = post(gateway).json()
    monkeypatch.setattr(web, "_action_result", lambda *_args: {
        "status": "partial", "findings": [], "limitations": ["PRIVATE evidence"],
        "calls": [], "draft": False})
    response = post(gateway, action="brief", scope=snapshot["scope"], signature=snapshot["signature"])
    assert response.status_code == 200
    invalid = gateway.post("/workspace?secret=PRIVATE_query", json={"private": "PRIVATE_prompt"},
                           headers={"Origin": ORIGIN, "X-Request-ID": "PRIVATE_request"})
    assert invalid.status_code == 422
    assert re.fullmatch(r"[a-f0-9]{32}", invalid.headers["x-request-id"])
    assert response.headers["x-request-id"] != invalid.headers["x-request-id"]
    metrics = gateway.app.state.monitor.snapshot()
    assert metrics["requests"] == 3 and metrics["errors"] == 1
    assert metrics["error_rate"] == 1 / 3 and metrics["fallbacks"] == 1
    assert metrics["duration_ms"] >= 0
    logs = "\n".join(record.message for record in caplog.records if record.name == "uvicorn.error.gateway")
    assert "PRIVATE" not in logs and snapshot["signature"] not in logs
    assert "route=workspace" in logs and "fallbacks=1" in logs


def test_monitor_stores_only_aggregates():
    monitor = Monitor()
    monitor.record("f" * 32, "PRIVATE_path", 503, 1.5)
    assert monitor.snapshot() == dict(requests=1, errors=1, error_rate=1.0, duration_ms=1.5, fallbacks=0)


def test_incompatible_demo_version_is_unavailable(gateway, monkeypatch):
    original = backend.Client.runs
    monkeypatch.setattr(backend.Client, "runs",
                        lambda self: [run | {"feature_hash": "retired"} for run in original(self)])
    assert gateway.get("/ready").json()["services"]["demo"] == "unavailable"
    assert post(gateway).status_code == 503
