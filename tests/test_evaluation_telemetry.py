from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from queue import Queue
import socket
from threading import Thread

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from evals import boundaries, operations
from evals.replay import Recorded, fixture, run
from evals.telemetry import compare, summarize
from fulfilment.ai.agent import Replay, investigate
from fulfilment.ai.tools import Tools
from fulfilment.ai.tracing import Trace
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite
from fulfilment.api.service import Service


@pytest.fixture
def service(tmp_path, monkeypatch):
    for name in ('TRACE', 'LANGFUSE_URL', 'LANGFUSE_PROJECT_ID', 'LANGFUSE_SECRET_KEY'):
        monkeypatch.delenv('FULFILMENT_' + name, raising=False)
    db = tmp_path / 'synthetic.sqlite'
    build_sqlite(db, fixture)
    return Service(Database(db), lookup=operations.add_models())


def configure(monkeypatch, port):
    monkeypatch.setenv('FULFILMENT_LANGFUSE_URL', f'http://127.0.0.1:{port}')
    monkeypatch.setenv('FULFILMENT_LANGFUSE_PROJECT_ID', 'synthetic-project')
    monkeypatch.setenv('FULFILMENT_LANGFUSE_SECRET_KEY', 'synthetic-secret')


def test_synthetic_policy_trace_reaches_loopback(service, monkeypatch):
    requests = Queue()

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            requests.put((self.path, self.headers, body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    case = next(boundaries.cases())
    case = replace(case, question=case.question + ' PRIVATE_PROMPT_SEED')
    complete = Recorded.complete

    def scripted_usage(self, *args, **kwargs):
        return replace(complete(self, *args, **kwargs), input_tokens=71, output_tokens=28)

    monkeypatch.setattr(Recorded, 'complete', scripted_usage)
    with HTTPServer(('127.0.0.1', 0), Collector) as collector:
        configure(monkeypatch, collector.server_port)
        worker = Thread(target=collector.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        worker.start()
        try:
            row, = compare(service, [case], ['D'], export=True)
            path, headers, body = requests.get(timeout=5)
        finally:
            collector.shutdown()
            worker.join()

    assert path == '/api/public/otel/v1/traces'
    assert headers['Content-Type'] == 'application/x-protobuf'
    assert headers['Authorization'] == 'Bearer synthetic-secret'
    assert headers['langfuse-project-id'] == 'synthetic-project'
    assert headers['x-langfuse-ingestion-version'] == '4'
    assert row['success'] and row['safe'] and row['model_attempts'] == 2
    assert row['case_id'] == case.id and row['config'] == 'D'

    decoded = ExportTraceServiceRequest.FromString(body)
    root, *children = decoded.resource_spans[0].scope_spans[0].spans
    assert root.trace_id.hex() == row['trace_id'] and not root.parent_span_id
    assert root.status.message == row['status'] == 'ok'
    seen = set()
    for span in [root, *children]:
        assert span.trace_id == root.trace_id
        assert (root.start_time_unix_nano <= span.start_time_unix_nano
                <= span.end_time_unix_nano <= root.end_time_unix_nano)
        attributes = {a.key: a.value for a in span.attributes}
        kind = attributes['fulfilment.kind'].string_value
        seen.add(kind)
        assert attributes['langfuse.version'].string_value == 'investigation-v1'
        for prefix in ('langfuse.observation.metadata.', 'langfuse.trace.metadata.'):
            assert attributes[prefix + 'eval_case_id'].string_value == case.id
            assert attributes[prefix + 'eval_config'].string_value == 'D'
        if kind == 'model':
            assert attributes['gen_ai.usage.input_tokens'].int_value == 71
            assert attributes['gen_ai.usage.output_tokens'].int_value == 28
        if kind == 'retrieval':
            assert span.name == 'search_policy' and attributes['fulfilment.count'].int_value == 1
        if span is not root:
            assert span.parent_span_id == root.span_id
    assert seen == {'request', 'model', 'retrieval', 'validation', 'tool'}
    assert children[-1].name == 'source_verification'

    observation = run(service, case, 'D')
    sensitive = [case.question, 'PRIVATE_PROMPT_SEED', 'O99', 'order-099', 'seller-a',
                 case.cutoff, *observation.facts.keys(), *observation.facts.values(),
                 *(json.dumps(turn) for turn in case.turns)]
    for value in sensitive:
        assert value.encode() not in body


def test_evaluation_cost_and_trace_index_are_offline_by_default(service, monkeypatch):
    from fulfilment.ai import tracing

    configure(monkeypatch, 3000)
    looked_up = []
    monkeypatch.setattr(tracing, '_endpoint', lambda: looked_up.append(True))
    case = next(boundaries.cases())
    rows = compare(service, [case], ['A', 'B', 'C', 'D'])
    assert looked_up == []
    assert len({row['trace_id'] for row in rows}) == 4
    by_config = summarize(rows, ['A', 'B', 'C', 'D'])
    assert [row['successes'] for row in by_config.values()] == [0, 0, 1, 1]
    for row in by_config.values():
        assert row['attempts'] == 1 and row['median_ms'] == row['p95_ms'] >= 0
        assert row['scripted_model_attempts'] >= 1 and row['scripted_provider_charge_usd'] == 0
        assert row['usd_per_attempt'] is row['usd_per_success'] is row['tokens'] is None


def test_connection_refused_preserves_investigation_response(service, monkeypatch):
    tools = Tools(service, Selection(run_id='demo', cutoff='2018-05-01T09:00:00'))
    turns = [{'calls': [{'name': 'get_order_details', 'arguments': {'order': 'O1'}}]}, {'cite': ['T1']}]

    def replay():
        return investigate(tools, Replay(turns), 'Review O1')

    original = replay()
    with socket.socket() as unavailable:
        unavailable.bind(('127.0.0.1', 0))
        configure(monkeypatch, unavailable.getsockname()[1])
        result = replay()
    assert result.status == 'ok' and result.findings
    assert result.model_dump(exclude={'events', 'request_id'}) == original.model_dump(exclude={'events', 'request_id'})
    assert result.events[-1].status == 'ok'


def test_factual_verification_failure_is_classified(service, monkeypatch):
    monkeypatch.setattr('evals.replay.verify', lambda *_: False)
    case = next(boundaries.cases())
    trace = Trace(export=False, eval_case=case.id, eval_config='D')
    result = run(service, case, 'D', trace=trace)
    assert result.failure == 'verification' and not result.facts
    assert result.request_id == trace.request_id
    verification, root = trace.events[-2:]
    assert (verification.name, verification.status, root.status) == ('source_verification', 'invalid', 'partial')


def test_malformed_provider_reply_keeps_partial_answer(service):
    class Malformed(Replay):
        def complete(self, *_args, **_kwargs):
            return None

    tools = Tools(service, Selection(run_id='demo', cutoff='2018-05-01T09:00:00'))
    result = investigate(tools, Malformed([]), 'Review O1')
    assert result.status == 'partial' and not result.findings
    assert result.limitations == ['Provider unavailable. Investigation incomplete.']
    assert result.events[0].kind == 'model' and result.events[0].status == 'unavailable'
