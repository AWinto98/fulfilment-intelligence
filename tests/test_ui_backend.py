import json
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.backend import Client, Unavailable
from fulfilment.api.database import Database
from fulfilment.api.main import create_app
from fulfilment.api.prepare import build_sqlite
from fulfilment.api.service import Service
from scripts.check_investigations import populate


DAY = dict(run_id="demo", cutoff="2018-05-01T09:00:00", strategy="milestone", capacity=100)
EARLIER = "2018-04-01"


class LocalTransport:
    def __init__(self, test_client):
        self.api = test_client
        self.requests = []

    def open(self, url, *, timeout):
        assert 0 < timeout <= 3
        parsed = urlsplit(url)
        assert parsed.hostname == "127.0.0.1"
        self.requests.append((parsed.path, parse_qs(parsed.query)))
        response = self.api.get(parsed.path + "?" + parsed.query)
        if response.status_code != 200:
            raise HTTPError(url, response.status_code, "", response.headers, BytesIO(response.content))
        return BytesIO(response.content)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("API_BRIEFINGS", raising=False)
    monkeypatch.setenv("FULFILMENT_TRACE", "off")
    sqlite = tmp_path / "ui.sqlite"
    build_sqlite(sqlite, populate)
    client = Client("http://127.0.0.1:8000")
    with TestClient(create_app(Service(Database(sqlite)))) as api:
        client._http = LocalTransport(api)
        yield client


def test_discovery_and_complete_queues(client):
    assert client.runs()[0]["source"] == "synthetic"
    assert [row["eligible"] for row in client.mornings("demo")] == [10, 120, 0]
    scope = DAY | {"capacity": 110}
    snapshot = client.snapshot(scope)
    assert snapshot["summary"] == dict(scope, eligible=120, selected=110, baseline_capacity=100, scenario=True)
    assert [row["rank"] for row in snapshot["orders"]] == list(range(1, 111))
    assert snapshot["orders"][0]["order_id"] == "order-061"
    assert snapshot["other"] == [f"order-{rank:03}" for rank in range(1, 111)]
    assert snapshot["comparison"]["shared_orders"] == 100
    assert snapshot["comparison"]["measurement"] == "queue_membership"
    pages = [params["offset"] for path, params in client._http.requests if path == "/v1/queue"]
    assert pages == [["0"], ["100"], ["0"], ["100"]]
    assert len(json.dumps(snapshot)) > 0


def test_empty_and_missing_mornings(client):
    empty = client.snapshot(DAY | {"cutoff": "2018-05-02T09:00:00"})
    assert empty["orders"] == empty["other"] == []
    assert empty["comparison"]["shared_orders"] == empty["summary"]["selected"] == 0
    with pytest.raises(Unavailable, match="selected morning"):
        client.snapshot(DAY | {"cutoff": "2018-05-03T09:00:00"})
    with pytest.raises(Unavailable, match="selected run"):
        client.mornings("missing")


def test_selected_details_and_offline_brief(client):
    details = client.action(DAY, "details", rank=1, earlier=EARLIER)
    assert details["seller"]["observed_deliveries"] == 30
    assert details["earlier"]["observed_deliveries"] == 20
    assert details["explanation"]["status"] == "unavailable"
    assert client.action(DAY, "details", earlier="2018-04-02")["earlier"] is None
    assert client.action(DAY, "details", earlier="2018-05-02")["earlier"] is None

    brief = client.action(DAY, "brief")
    assert brief["status"] == "ok"
    assert [row["id"] for row in brief["findings"]] == ["morning.queue", "morning.comparison"]
    assert "100 of 120" in brief["findings"][0]["text"]


@pytest.mark.parametrize(("kind", "expected_call", "expected_fact"), [
    ("summary", "get_morning_summary", "T1.morning.queue"),
    ("capacity", "simulate_capacity", "T1.capacity.change"),
    ("order", "get_order_details", "T1.O1.order.priority"),
    ("policy", "search_policy", "T1.O1.policy"),
    ("trend", "compare_time_periods", "T1.S1.trend.late_share"),
    ("draft", "draft_escalation", "T1.draft.O1"),
])
def test_investigations_use_existing_tools(client, kind, expected_call, expected_fact):
    result = client.action(DAY, kind, earlier=EARLIER)
    assert result["status"] == "ok"
    assert result["calls"] == [expected_call]
    assert expected_fact in {row["id"] for row in result["findings"]}
    assert result["draft"] == (kind == "draft")
    if kind == "policy":
        assert any("Source passage" in row["text"] for row in result["findings"])
    if kind == "trend":
        assert any("+5.00 percentage points" in row["text"] for row in result["findings"])


def test_rank_scope_and_sample_gaps(client):
    no_order = client.action(DAY | {"capacity": 50}, "draft", rank=51)
    assert no_order["status"] == "clarify"
    assert not no_order["draft"]
    assert not client._http.requests
    assert client.action(DAY, "trend", earlier="2018-05-01")["status"] == "clarify"

    flipped = DAY | {"strategy": "deadline"}
    assert client.action(flipped, "details")["seller"]["observed_deliveries"] == 4
    assert client.action(flipped, "trend", earlier=EARLIER)["status"] == "partial"
    answer = client.action(flipped, "draft", rank=2)
    assert [row["id"] for row in answer["findings"]] == ["T1.draft.O2"]


@pytest.mark.parametrize("location", [
    "https://127.0.0.1:8000", "http://example.invalid", "http://127.0.0.1:8000/path",
    "http://127.0.0.1:8000@192.0.2.1", "http://name@127.0.0.1:8000",
])
def test_remote_origins_and_credentials_rejected(location):
    with pytest.raises(Unavailable, match="loopback"):
        Client(location)


@pytest.mark.parametrize("response", [TimeoutError(), URLError("private"), BytesIO(b"{")])
def test_transport_and_schema_failures_are_safe(client, monkeypatch, response):
    def open_response(url, *, timeout):
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(client._http, "open", open_response)
    with pytest.raises(Unavailable, match="operational API"):
        client.runs()


def test_cross_scope_data_rejected(client, monkeypatch):
    original = client._http.open

    def open_response(url, *, timeout):
        with original(url, timeout=timeout) as response:
            payload = json.load(response)
        payload["orders"][0]["strategy"] = "deadline"
        return BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(client._http, "open", open_response)
    with pytest.raises(Unavailable, match="inconsistent data"):
        client.snapshot(DAY)
