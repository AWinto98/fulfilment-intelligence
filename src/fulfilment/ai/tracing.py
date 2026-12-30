"""Request-scoped investigation metadata and optional loopback OTLP export."""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from dataclasses import dataclass
from http.client import HTTPConnection
import os
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4


PROMPT_VERSION = "investigation-v1"
_KINDS = {
    "model": "generation", "tool": "tool", "validation": "guardrail",
    "retrieval": "retriever", "request": "agent",
}
_NAMES = frozenset({
    "get_morning_summary", "get_high_risk_orders", "get_order_details",
    "get_seller_performance", "get_risk_explanation", "compare_time_periods",
    "simulate_capacity", "draft_escalation", "search_policy", "turn", "answer", "proposal",
    "source_verification", "unknown",
})
_STATUSES = frozenset({
    "ok", "error", "timeout", "invalid", "denied", "missing", "duplicate",
    "budget", "unavailable",
})
_FINAL_STATUSES = frozenset({"ok", "partial", "clarify"})
_EVAL_CASE = re.compile(r"(?:numeric|explanation|multi|policy|insufficient|guardrail)(?:0[1-9]|1[0-9]|20)")
_MAX_EVENTS = 63
_OTLP_PATH = "/api/public/otel/v1/traces"
_SOCKET_TIMEOUT = 0.05
_EXPORT = ThreadPoolExecutor(max_workers=1, thread_name_prefix="local-trace")
_SLOT = BoundedSemaphore(1)


@dataclass(frozen=True, slots=True)
class Event:
    kind: str
    name: str
    status: str
    started_ns: int
    ended_ns: int
    count: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    version: str = PROMPT_VERSION

    @property
    def duration_ms(self) -> float:
        return (self.ended_ns - self.started_ns) / 1_000_000


def _count(value: int | None) -> int | None:
    if type(value) is int and 0 <= value <= 2**31 - 1:
        return value
    return None


class Trace:
    def __init__(
        self, request_id: str | None = None, *, deadline: float | None = None,
        export: bool = True, eval_case: str | None = None, eval_config: str | None = None,
    ):
        self._deadline = deadline
        self._export = export
        self._evaluation = None
        if (type(eval_case) is str and _EVAL_CASE.fullmatch(eval_case) and type(eval_config) is str
                and eval_config in {"A", "B", "C", "D"}):
            self._evaluation = (eval_case, eval_config)
        self._enabled = os.getenv("FULFILMENT_TRACE") != "off"
        self._events: list[Event] = []
        self._finished = False
        self._started = time.monotonic()
        self._epoch_ns = time.time_ns()
        if type(request_id) is str and re.fullmatch("[0-9a-f]{32}", request_id) and int(request_id, 16):
            self._request_id = request_id
        else:
            self._request_id = uuid4().hex

    @property
    def request_id(self) -> str:
        return self._request_id

    @property
    def events(self) -> tuple[Event, ...]:
        return tuple(self._events)

    def _timestamp(self, monotonic: float) -> int:
        return self._epoch_ns + int((monotonic - self._started) * 1_000_000_000)

    def record(
        self, kind: str, name: str, started: float, *, status: str = "ok",
        count: int = 0, input_tokens: int | None = None, output_tokens: int | None = None,
    ) -> None:
        if not self._enabled or self._finished or len(self._events) >= _MAX_EVENTS:
            return
        if type(kind) is not str or kind not in _KINDS or kind == "request":
            return
        if type(name) is not str or name not in _NAMES:
            name = "unknown"
        if type(status) is not str or status not in _STATUSES:
            status = "error"
        ended = time.monotonic()
        if type(started) not in (int, float) or not (self._started <= started <= ended):
            started = ended
        self._events.append(Event(
            kind, name, status, self._timestamp(started), self._timestamp(ended),
            _count(count) or 0, _count(input_tokens), _count(output_tokens),
        ))

    def finish(self, status: str) -> None:
        if not self._enabled or self._finished:
            return
        self._finished = True
        if type(status) is not str or status not in _FINAL_STATUSES:
            status = "partial"
        root = Event(
            "request", "investigation", status, self._epoch_ns,
            self._timestamp(time.monotonic()), len(self._events),
        )
        self._events.append(root)
        if not self._export:
            return
        try:
            endpoint = _endpoint()
            if endpoint and _SLOT.acquire(blocking=False):
                try:
                    future = _EXPORT.submit(
                        _export, endpoint, self._request_id, root, self._events[:-1], self._evaluation,
                    )
                except Exception:
                    _SLOT.release()
                    raise
                future.add_done_callback(lambda _: _SLOT.release())
                remaining = self._deadline - time.monotonic() if self._deadline is not None else 1
                future.result(timeout=max(0, min(remaining, 0.1)))
        except Exception:
            # An optional dependency, configuration or transport failure cannot affect a response.
            return


def _export(endpoint, request_id, root, children, evaluation):
    _post(*endpoint, _encode(request_id, root, children, evaluation))


def _endpoint() -> tuple[str, int, dict[str, str]] | None:
    origin = os.getenv("FULFILMENT_LANGFUSE_URL")
    project = os.getenv("FULFILMENT_LANGFUSE_PROJECT_ID")
    secret = os.getenv("FULFILMENT_LANGFUSE_SECRET_KEY")
    if not origin or not project or not secret:
        return None
    url = urlsplit(origin)
    if (
        url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or url.username is not None or url.password is not None
        or url.path not in {"", "/"} or url.query or url.fragment or url.port == 0
    ):
        return None
    host = "127.0.0.1" if url.hostname == "localhost" else url.hostname
    return host, url.port or 80, {"Authorization": "Bearer " + secret, "langfuse-project-id": project}


def _encode(
    request_id: str, root: Event, children: list[Event], evaluation: tuple[str, str] | None,
) -> bytes:
    # Build OTLP directly so no SDK instrumentation, resource detectors or ambient exporters run.
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    request = ExportTraceServiceRequest()
    resource = request.resource_spans.add()
    resource.resource.attributes.add(key="service.name").value.string_value = "fulfilment"
    scope = resource.scope_spans.add()
    scope.scope.name = "fulfilment.ai"
    parent_id = uuid4().bytes[:8]
    for index, event in enumerate([root, *children], 1):
        span = scope.spans.add(
            trace_id=bytes.fromhex(request_id), span_id=parent_id if index == 1 else uuid4().bytes[:8],
            parent_span_id=parent_id if index > 1 else b"", name=event.name, kind=1,
            start_time_unix_nano=event.started_ns, end_time_unix_nano=event.ended_ns,
        )
        span.status.code = 1 if event.status in {"ok", "clarify"} else 2
        span.status.message = event.status
        span.attributes.add(key="langfuse.trace.name").value.string_value = root.name
        span.attributes.add(key="langfuse.version").value.string_value = event.version
        span.attributes.add(key="langfuse.observation.type").value.string_value = _KINDS[event.kind]
        span.attributes.add(key="fulfilment.kind").value.string_value = event.kind
        span.attributes.add(key="fulfilment.status").value.string_value = event.status
        span.attributes.add(key="fulfilment.count").value.int_value = event.count
        if event.status not in {"ok", "clarify"}:
            span.attributes.add(key="fulfilment.failure_category").value.string_value = event.status
        if evaluation:
            case, config = evaluation
            span.attributes.add(key="langfuse.observation.metadata.eval_case_id").value.string_value = case
            span.attributes.add(key="langfuse.observation.metadata.eval_config").value.string_value = config
            span.attributes.add(key="langfuse.trace.metadata.eval_case_id").value.string_value = case
            span.attributes.add(key="langfuse.trace.metadata.eval_config").value.string_value = config
            if event.kind == "model":
                span.attributes.add(key="gen_ai.request.model").value.string_value = "scripted-offline"
        if event.input_tokens is not None:
            span.attributes.add(key="gen_ai.usage.input_tokens").value.int_value = event.input_tokens
        if event.output_tokens is not None:
            span.attributes.add(key="gen_ai.usage.output_tokens").value.int_value = event.output_tokens
    return request.SerializeToString()


def _post(host: str, port: int, authorization: dict[str, str], body: bytes) -> None:
    connection = HTTPConnection(host, port, timeout=_SOCKET_TIMEOUT)
    try:
        connection.request("POST", _OTLP_PATH, body=body, headers={
            **authorization,
            "Content-Type": "application/x-protobuf",
            "x-langfuse-ingestion-version": "4",
        })
        # Wait for at most one byte. A slow response cannot extend the socket timeout.
        connection.sock.recv(1)
    finally:
        connection.close()
