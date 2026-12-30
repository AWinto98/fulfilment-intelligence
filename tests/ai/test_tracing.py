import time

import pytest

from fulfilment.ai import tracing


REQUEST_ID = "0123456789abcdef0123456789abcdef"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for key in (
        "FULFILMENT_TRACE", "FULFILMENT_LANGFUSE_URL",
        "FULFILMENT_LANGFUSE_PROJECT_ID", "FULFILMENT_LANGFUSE_SECRET_KEY",
    ):
        monkeypatch.delenv(key, raising=False)


def configure(monkeypatch, url="http://localhost:3000"):
    monkeypatch.setenv("FULFILMENT_LANGFUSE_URL", url)
    monkeypatch.setenv("FULFILMENT_LANGFUSE_PROJECT_ID", "synthetic-project")
    monkeypatch.setenv("FULFILMENT_LANGFUSE_SECRET_KEY", "synthetic-secret-key")


def test_local_events_without_ambient_export(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Tracing tried to connect without explicit configuration")

    monkeypatch.setattr(tracing, "HTTPConnection", unexpected)
    monkeypatch.setenv("LANGFUSE_HOST", "http://localhost:3000")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
    trace = tracing.Trace(REQUEST_ID)
    trace.record("tool", "get_order_details", time.monotonic(), count=3)
    trace.finish("ok")
    trace.finish("partial")
    trace.record("model", "turn", time.monotonic())
    tool, root = trace.events
    assert (tool.kind, tool.name, tool.count) == ("tool", "get_order_details", 3)
    assert (root.kind, root.name, root.status, root.version) == (
        "request", "investigation", "ok", "investigation-v1",
    )
    assert root.started_ns <= tool.started_ns <= tool.ended_ns <= root.ended_ns
    assert root.duration_ms >= tool.duration_ms >= 0


def test_disabled_tracing(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv("FULFILMENT_TRACE", "off")

    def unexpected():
        pytest.fail("Disabled tracing tried to configure an endpoint")

    monkeypatch.setattr(tracing, "_endpoint", unexpected)
    trace = tracing.Trace(REQUEST_ID)
    trace.record("model", "turn", time.monotonic())
    trace.finish("ok")
    assert trace.events == ()


@pytest.mark.parametrize("url", [
    "http://localhost.attacker.example:3000", "http://192.168.1.2:3000",
    "http://localhost@192.168.1.2:3000", "http://name@localhost:3000",
    "http://localhost:3000/configured/path", "http://localhost:3000/?bad=yes",
    "http://localhost:notaport", "https://localhost:3000",
])
def test_export_rejects_disallowed_origins(monkeypatch, url):
    configure(monkeypatch, url)

    def unexpected(*args, **kwargs):
        pytest.fail("Tracing tried to connect to a disallowed origin")

    monkeypatch.setattr(tracing, "HTTPConnection", unexpected)
    trace = tracing.Trace(REQUEST_ID)
    trace.finish("ok")
    assert trace.events[-1].status == "ok"


def test_unavailable_collector_preserves_metadata(monkeypatch):
    configure(monkeypatch)
    # Wait for the worker before removing the transport mock. A first-time
    # protobuf import can outlast the caller's intentionally short timeout.
    from threading import Event
    attempted = Event()
    attempts = []

    def unavailable(*args, **kwargs):
        attempts.append((args, kwargs))
        attempted.set()
        raise TimeoutError("synthetic private failure detail")

    monkeypatch.setattr(tracing, "HTTPConnection", unavailable)
    trace = tracing.Trace(REQUEST_ID)
    trace.finish("ok")
    trace.finish("ok")
    assert attempted.wait(5)
    assert len(attempts) == 1
    assert attempts[0][1]["timeout"] <= 0.1
    assert trace.events[-1].status == "ok"
    assert "private failure" not in repr(trace.events)


def test_redacted_otlp_wire_payload(monkeypatch):
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    configure(monkeypatch)
    monkeypatch.setenv("HTTP_PROXY", "http://non-loopback.example:8888")
    connections = []

    class Connection:
        def __init__(self, host, port, *, timeout):
            assert (host, port) == ("127.0.0.1", 3000)
            self.sock = self
            self.closed = False
            connections.append(self)

        def request(self, method, path, *, headers, body):
            assert (method, path) == ("POST", "/api/public/otel/v1/traces")
            assert headers["Content-Type"] == "application/x-protobuf"
            assert headers["x-langfuse-ingestion-version"] == "4"
            assert headers["Authorization"] == "Bearer synthetic-secret-key"
            assert headers["langfuse-project-id"] == "synthetic-project"
            self.body = body

        def recv(self, size):
            assert size == 1
            return b"H"

        def close(self):
            self.closed = True

    monkeypatch.setattr(tracing, "HTTPConnection", Connection)
    trace = tracing.Trace(REQUEST_ID, eval_case="synthetic private order ID", eval_config="D")
    trace.record("model", "turn", time.monotonic(), input_tokens=71, output_tokens=28)
    trace.record(
        "tool", "synthetic private order ID", time.monotonic(),
        status="synthetic private tool failure", count=-1,
    )
    trace.record("synthetic private prompt", "unknown", time.monotonic())
    trace.record("validation", "answer", time.monotonic(), status="invalid")
    trace.record("retrieval", "unknown", time.monotonic(), input_tokens=True)
    trace.finish("synthetic private response")
    trace.finish("partial")

    (connection,) = connections
    assert connection.closed
    assert b"synthetic" not in connection.body
    assert "synthetic" not in repr(trace.events)
    request = ExportTraceServiceRequest.FromString(connection.body)
    root, model, tool, validation, retrieval = request.resource_spans[0].scope_spans[0].spans
    assert root.status.message == "partial"
    assert root.parent_span_id == b""
    assert root.trace_id.hex() == REQUEST_ID
    for span in (model, tool, validation, retrieval):
        assert span.parent_span_id == root.span_id
        assert span.trace_id == root.trace_id
        assert root.start_time_unix_nano <= span.start_time_unix_nano <= span.end_time_unix_nano
        assert span.end_time_unix_nano <= root.end_time_unix_nano
    model_attrs = {attribute.key: attribute.value for attribute in model.attributes}
    assert model_attrs["langfuse.observation.type"].string_value == "generation"
    assert model_attrs["langfuse.version"].string_value == "investigation-v1"
    assert model_attrs["gen_ai.usage.input_tokens"].int_value == 71
    assert model_attrs["gen_ai.usage.output_tokens"].int_value == 28
    assert tool.name == "unknown"
    assert tool.status.message == "error"
    assert validation.status.message == "invalid"
    validation_attrs = {attribute.key: attribute.value for attribute in validation.attributes}
    assert validation_attrs["fulfilment.failure_category"].string_value == "invalid"
    assert all("eval_" not in attribute.key for span in (root, model, tool, validation, retrieval)
               for attribute in span.attributes)
    assert all(attribute.key != "gen_ai.usage.input_tokens" for attribute in retrieval.attributes)


def test_large_event_counts_are_bounded():
    trace = tracing.Trace(REQUEST_ID)
    for _ in range(1000):
        trace.record("model", "turn", float("nan"), count=2**63)
    trace.finish("ok")
    children, root = trace.events[:-1], trace.events[-1]
    assert len(children) == root.count == 63
    assert all(event.count == 0 and event.duration_ms == 0 for event in children)


def test_investigation_trace_is_private_and_survives_collector_failure(tmp_path, monkeypatch):
    from fulfilment.ai.agent import Replay, investigate
    from fulfilment.ai.tools import Tools
    from fulfilment.api.contracts import Selection
    from fulfilment.api.database import Database
    from fulfilment.api.prepare import build_sqlite, demo
    from fulfilment.api.service import Service
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    path = tmp_path / "demo.sqlite"
    build_sqlite(path, demo)
    tools = Tools(Service(Database(path)), Selection(run_id="demo", cutoff="2018-05-01T09:00:00"))
    configure(monkeypatch)
    sent = []

    def unavailable(host, port, authorization, body):
        sent.append(body)
        raise TimeoutError

    monkeypatch.setattr(tracing, "_post", unavailable)
    turns = [{"calls": [{"name": "get_order_details", "arguments": {"order": "O1"}}]}, {"cite": ["T1"]}]
    result = investigate(tools, Replay(turns), "PRIVATE_SEED review O1")
    assert result.status == "ok" and result.findings
    assert [e.kind for e in result.events] == ["model", "validation", "tool", "model", "validation", "request"]
    wire, = sent
    spans = ExportTraceServiceRequest.FromString(wire).resource_spans[0].scope_spans[0].spans
    assert all(span.trace_id.hex() == result.request_id for span in spans)
    for secret in ("PRIVATE_SEED", "order-001", "seller-b", "demo", result.findings[0].text):
        assert secret.encode() not in wire


def test_export_wait_respects_remaining_budget(monkeypatch):
    from threading import Event

    release = Event()
    configure(monkeypatch)
    monkeypatch.setattr(tracing, "_post", lambda *args: release.wait(2))
    start = time.monotonic()
    trace = tracing.Trace(REQUEST_ID, deadline=start + .01)
    try:
        trace.finish("ok")
        assert time.monotonic() - start < .09
    finally:
        release.set()
