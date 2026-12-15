import json
from threading import Event

import pytest
from fastapi.testclient import TestClient

from fulfilment.ai.briefing import Fake, Limits, generate
from fulfilment.ai.evidence import packet
from fulfilment.ai.provider import OpenAIProvider, Reply, Transient
from fulfilment.api.contracts import Selection
from fulfilment.api.database import Database
from fulfilment.api.main import create_app
from fulfilment.api.prepare import build_sqlite, demo
from fulfilment.api.service import Service

DAY = dict(run_id="demo", cutoff="2018-05-01T09:00:00")
GOOD = '{"action":"seller_follow_up","evidence_ids":["order.routing","order.priority","order.deadline"]}'


@pytest.fixture
def service(tmp_path):
    path = tmp_path / "demo.sqlite"
    build_sqlite(path, demo)
    return Service(Database(path))


@pytest.fixture
def order(service):
    return packet(service, Selection(**DAY), "order-001")


class Replay:
    source = "fake"

    def __init__(self, *turns):
        self.turns = iter(turns)
        self.calls = []

    def complete(self, instructions, data, *, timeout, max_tokens):
        self.calls.append((instructions, data, timeout, max_tokens))
        turn = next(self.turns)
        if isinstance(turn, Exception):
            raise turn
        return Reply(turn, 15, 9)


@pytest.mark.parametrize("bad", [
    '{"action":"carrier_follow_up",' + GOOD[1:],
    GOOD.replace('"order.priority",', ''),
    "", "not JSON", "{}", GOOD.replace("order.deadline", "other.order"),
    GOOD.replace("order.routing", "order.approval"),
    GOOD.replace("seller_follow_up", "carrier_follow_up"),
    GOOD.replace("order.deadline", "order.routing"),
    GOOD[:-1] + ',"score":0.999999}',
    GOOD[:-1] + ',"text":"The seller caused the delay."}',
])
def test_fail_closed(order, bad):
    provider = Replay(bad, bad)
    result = generate(order, provider)
    assert result.source == "fallback" and result.fallback_reason == "invalid"
    assert result.usage.invalid == result.usage.attempts == 2
    assert result.action == "seller_follow_up" and result.human_review_required
    assert result.limitations == order.limitations
    assert all(f in order.facts for f in result.findings)
    assert "0.999999" not in result.model_dump_json()
    assert "caused the delay" not in result.model_dump_json()


def test_repair_once_and_count_all_usage(order):
    provider = Replay("malicious content", GOOD)
    result = generate(order, provider)
    assert result.source == "fake" and result.fallback_reason is None
    assert [f.id for f in result.findings] == ["order.routing", "order.priority", "order.deadline"]
    assert result.usage.input_tokens == 30 and result.usage.output_tokens == 18
    assert result.usage.cost_usd is None
    for prompt, data, timeout, tokens in provider.calls:
        assert "malicious content" not in prompt + data
        assert "order-001" not in data and "seller-b" not in data
        assert 0 < timeout <= 8 and tokens == 256
        assert json.loads(data)["kind"] == "order"


def test_transient_limits_and_deadline(order):
    result = generate(order, Replay(Transient(), "", GOOD))
    assert result.source == "fake" and result.usage.attempts == 3
    assert result.usage.input_tokens is None
    result = generate(order, Replay(Transient(), Transient(), GOOD))
    assert result.fallback_reason == "transient" and result.usage.transient == 2
    result = generate(order, Replay(TimeoutError(), GOOD))
    assert result.fallback_reason == "timeout" and result.usage.attempts == 1


def test_provider_ignoring_timeout(order):
    release = Event()

    class Slow(Fake):
        def complete(self, *args, **kwargs):
            release.wait(2)
            return Reply(GOOD)

    try:
        result = generate(order, Slow(), Limits(seconds=0.05))
        assert result.fallback_reason == "timeout" and result.usage.elapsed_ms < 1500
    finally:
        release.set()


def test_budgets_and_missing_credentials(order, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = generate(order, OpenAIProvider(model="offline"))
    assert result.fallback_reason == "unavailable" and result.source == "fallback"
    result = generate(order, Replay(GOOD), Limits(input_bytes=5))
    assert result.fallback_reason == "budget" and result.usage.attempts == 0
    assert generate(order, Replay("a"*2049)).fallback_reason == "budget"
    assert generate(order, Replay(GOOD), Limits(output_tokens=8)).fallback_reason == "budget"


def test_endpoint_offline(service, monkeypatch, caplog):
    monkeypatch.delenv("API_BRIEFINGS", raising=False)
    path = "/v1/briefing"
    with TestClient(create_app(service)) as client:
        assert client.post(path, params=DAY).status_code == 404
    monkeypatch.setenv("API_BRIEFINGS", "fake")
    with TestClient(create_app(service)) as client:
        data = client.post(path, params=DAY).json()
        assert data["source"] == "fake" and data["action"] == "review_queue"
        assert data["findings"][0]["id"] == "morning.queue"
        data = client.post(path, params=dict(DAY, order_id="order-001")).json()
        assert data["kind"] == "order" and data["action_evidence_id"] == "order.routing"
        assert data["cutoff"] == DAY["cutoff"] and data["human_review_required"]
        assert "order-001" not in json.dumps(data)
        assert client.post(path, params=dict(DAY, order_id="unknown")).status_code == 404
        assert client.post(path, params=dict(DAY, order_id="x"*129)).status_code == 422
        assert client.post(path, params=dict(DAY, capacity=501)).status_code == 422
        assert client.get(path, params=DAY).status_code == 405
    assert all("order-001" not in r.message for r in caplog.records
               if r.name == "uvicorn.error.fulfilment")


def test_outside_capacity_stays_visible_with_model(service):
    from fulfilment.ai.evidence import Fact

    original = packet(service, Selection(**DAY), "order-101")
    score = Fact(id="model.score", text="Uncalibrated ranking score 0.31.")
    supplied = original.model_copy(update={"facts": [*original.facts, score]})
    for provider in (Fake(), Replay(GOOD, GOOD)):
        result = generate(supplied, provider)
        assert score in result.findings
        assert any("outside the requested top 100" in fact.text for fact in result.findings)
        if isinstance(provider, Replay):
            assert result.fallback_reason == "invalid"
