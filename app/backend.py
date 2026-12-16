"""The Streamlit application's read-only boundary with the operational API."""
from datetime import date, datetime
from http.client import HTTPException
from math import isfinite
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from pydantic import BaseModel, TypeAdapter, ValidationError

from fulfilment.ai.agent import Replay, investigate
from fulfilment.ai.briefing import Fake, generate
from fulfilment.ai.evidence import packet
from fulfilment.ai.tools import Tools
from fulfilment.api.contracts import (
    Comparison, Error, Explanation, Identifier, Morning, Order, Page, Queue,
    Run, Scope, Selection, Seller, Summary, Unavailable as ExplanationUnavailable,
)
from fulfilment.api.service import Missing


class Unavailable(RuntimeError):
    """A display-safe error for the operator."""


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_IDENTIFIER = TypeAdapter(Identifier)
_RUNS = TypeAdapter(list[Run])
_MORNINGS = TypeAdapter(list[Morning])
_EXPLANATION = TypeAdapter(Explanation | ExplanationUnavailable)
_QUEUE_SUMMARY = set(Summary.model_fields)
_PAGE_SIZE = 100
_ORDER_TOOLS = {
    "order": "get_order_details",
    "policy": "search_policy",
    "draft": "draft_escalation",
}


def _scope(model: Scope) -> dict:
    return model.model_dump(mode="json", include={"run_id", "cutoff"})


def _record(model: BaseModel) -> dict:
    return model.model_dump(mode="json", by_alias=True)


def _require(condition: bool) -> None:
    if not condition:
        raise Unavailable("The operational API returned inconsistent data. Reload this morning.")


def _maybe(read, *args):
    try:
        return _record(read(*args))
    except Missing:
        return None


def _result(status, *, findings=(), limitations=(), calls=(), draft=False):
    return dict(status=status, findings=[_record(fact) for fact in findings],
                limitations=list(limitations), calls=list(calls), draft=draft)


class _APIService:
    """Implement the typed reads used by evidence packets and investigation tools."""

    def __init__(self, client):
        self.client = client

    def summary(self, selection: Selection) -> Summary:
        value = self.client._read("summary", Summary, **_record(selection))
        _require(value.model_dump(include=set(Selection.model_fields)) == selection.model_dump()
                 and value.selected == min(value.eligible, value.capacity)
                 and value.eligible >= 0)
        return value

    def queue(self, selection: Selection, page: Page) -> Queue:
        value = self.client._read("queue", Queue, **_record(selection), **_record(page))
        _require(value.model_dump(include=set(Selection.model_fields)) == selection.model_dump()
                 and value.offset == page.offset and value.limit == page.limit
                 and value.selected == min(value.eligible, value.capacity)
                 and value.eligible >= 0
                 and len(value.orders) == min(page.limit, max(0, value.selected - page.offset)))
        for rank, row in enumerate(value.orders, page.offset + 1):
            _require(_scope(row) == _scope(selection) and row.strategy == selection.strategy
                     and row.rank == rank)
        return value

    def order(self, selection: Selection, order_id: str) -> Order:
        value = self.client._read(f"orders/{self.client._identifier(order_id)}", Order,
                                  **_scope(selection), strategy=selection.strategy)
        _require(_scope(value) == _scope(selection) and value.strategy == selection.strategy
                 and value.order_id == order_id and value.rank <= selection.capacity)
        return value

    def seller(self, scope: Scope, seller_id: str) -> Seller:
        value = self.client._read(f"sellers/{self.client._identifier(seller_id)}", Seller, **_scope(scope))
        _require(_scope(value) == _scope(scope) and value.seller_id == seller_id)
        return value

    def comparison(self, selection: Selection) -> Comparison:
        value = self.client._read("capacity-comparison", Comparison, **_scope(selection),
                                  capacity=selection.capacity)
        selected = min(value.eligible, value.capacity)
        _require(_scope(value) == _scope(selection) and value.capacity == selection.capacity
                 and value.selected_per_strategy == selected and 0 <= value.shared_orders <= selected
                 and value.deadline_only == value.milestone_only == selected - value.shared_orders)
        return value

    def explanation(self, selection: Selection, order_id: str) -> Explanation | ExplanationUnavailable:
        value = self.client._read(f"orders/{self.client._identifier(order_id)}/explanation",
                                  _EXPLANATION, **_scope(selection), strategy=selection.strategy)
        if isinstance(value, Explanation):
            _require(value.version.run_id == selection.run_id and value.cutoff == selection.cutoff
                     and value.order_id == order_id)
        return value


class Client:
    """Use one local HTTP origin with bounded reads and no ambient proxies."""

    def __init__(self, base_url: str, *, timeout: float = 3.0):
        try:
            origin = urlsplit(base_url)
            valid = (origin.scheme == "http" and origin.hostname in {"127.0.0.1", "::1"}
                     and origin.username is None and origin.password is None
                     and origin.path in {"", "/"} and not origin.query and not origin.fragment
                     and (origin.port is None or origin.port > 0)
                     and isfinite(timeout) and timeout > 0)
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise Unavailable("Use a loopback HTTP origin such as http://127.0.0.1:8000.")
        self._origin = origin.geturl().rstrip("/")
        self._timeout = timeout
        self._http = build_opener(ProxyHandler({}), _NoRedirects())
        self._service = _APIService(self)

    @staticmethod
    def _identifier(value: str) -> str:
        try:
            return quote(_IDENTIFIER.validate_python(value), safe="")
        except ValidationError:
            raise Unavailable("The selected identifier is invalid.") from None

    @staticmethod
    def _selection(scope: dict) -> Selection:
        try:
            selection = Selection.model_validate(scope)
            if selection.cutoff.microsecond:
                raise ValueError
            return selection
        except ValueError:
            raise Unavailable("Check the run, cutoff, strategy and capacity.") from None

    def _read(self, endpoint, schema, **params):
        query = f"?{urlencode(params)}" if params else ""
        try:
            with self._http.open(f"{self._origin}/v1/{endpoint}{query}", timeout=self._timeout) as response:
                body = response.read(2 * 1024 * 1024 + 1)
                _require(len(body) <= 2 * 1024 * 1024)
            if isinstance(schema, TypeAdapter):
                return schema.validate_json(body)
            return schema.model_validate_json(body)
        except HTTPError as error:
            with error:
                if error.code == 404:
                    try:
                        code = Error.model_validate_json(error.read(4096)).code
                    except (OSError, HTTPException, ValidationError):
                        code = ""
                    if code in {"unknown_run", "unknown_morning", "unknown_order", "unknown_seller"}:
                        raise Missing(code.removeprefix("unknown_")) from None
                if error.code == 422:
                    raise Unavailable("The operational API could not use this selection.") from None
            raise Unavailable("The operational API is unavailable. Check the local service.") from None
        except (OSError, HTTPException):
            raise Unavailable("The operational API is unavailable. Check the local service.") from None
        except ValidationError:
            raise Unavailable("The operational API returned invalid data.") from None

    def _collect(self, endpoint, schema, **params):
        records = []
        for offset in range(0, 100_001, _PAGE_SIZE):
            page = self._read(endpoint, schema, offset=offset, limit=_PAGE_SIZE, **params)
            records.extend(page)
            if len(page) < _PAGE_SIZE:
                return records
            _require(len(page) == _PAGE_SIZE)
        raise Unavailable("The operational API could not return the entire list.")

    def runs(self) -> list[dict]:
        runs = self._collect("runs", _RUNS)
        _require(len({run.run_id for run in runs}) == len(runs))
        return [_record(run) for run in runs]

    def mornings(self, run_id: str) -> list[dict]:
        self._identifier(run_id)
        try:
            mornings = self._collect("mornings", _MORNINGS, run_id=run_id)
        except Missing:
            raise Unavailable("The selected run is unavailable. Reload the run list.") from None
        _require(all(row.run_id == run_id for row in mornings)
                 and len({row.cutoff for row in mornings}) == len(mornings))
        return [_record(row) for row in mornings]

    def _queue(self, selection: Selection) -> tuple[dict, list[Order]]:
        first = self._service.queue(selection, Page(limit=_PAGE_SIZE))
        summary = first.model_dump(mode="json", include=_QUEUE_SUMMARY)
        rows = list(first.orders)
        for offset in range(_PAGE_SIZE, first.selected, _PAGE_SIZE):
            page = self._service.queue(selection, Page(offset=offset, limit=_PAGE_SIZE))
            _require(page.model_dump(mode="json", include=_QUEUE_SUMMARY) == summary)
            rows.extend(page.orders)
        _require(len({row.order_id for row in rows}) == len(rows))
        return summary, rows

    def snapshot(self, scope: dict) -> dict:
        selection = self._selection(scope)
        other_strategy = "milestone" if selection.strategy == "deadline" else "deadline"
        try:
            summary, orders = self._queue(selection)
            other_summary, other_orders = self._queue(selection.model_copy(update={"strategy": other_strategy}))
            comparison = self._service.comparison(selection)
        except Missing:
            raise Unavailable("The selected morning is unavailable. Reload the morning list.") from None
        other_ids = [row.order_id for row in other_orders]
        _require(summary["selected"] == other_summary["selected"] == comparison.selected_per_strategy
                 and summary["eligible"] == other_summary["eligible"] == comparison.eligible
                 and summary["baseline_capacity"] == other_summary["baseline_capacity"] == comparison.baseline_capacity
                 and summary["scenario"] == other_summary["scenario"] == comparison.scenario
                 and len({row.order_id for row in orders}.intersection(other_ids)) == comparison.shared_orders)
        return dict(summary=summary, orders=[_record(row) for row in orders],
                    comparison=_record(comparison), other=other_ids)

    def _selected(self, selection: Selection, rank: int) -> Order:
        if type(rank) is not int or not 1 <= rank <= selection.capacity:
            raise Missing("order")
        queue = self._service.queue(selection, Page(offset=rank - 1, limit=1))
        if not queue.orders:
            raise Missing("order")
        return queue.orders[0]

    def _details(self, selection: Selection, order: Order, earlier) -> dict:
        seller = earlier_seller = None
        if order.seller_id is not None:
            seller = _maybe(self._service.seller, selection, order.seller_id)
            earlier_day = _earlier_day(selection, earlier)
            if earlier_day is not None:
                prior = selection.model_copy(update={"cutoff": datetime.combine(earlier_day, selection.cutoff.time())})
                earlier_seller = _maybe(self._service.seller, prior, order.seller_id)
        return dict(seller=seller, explanation=_maybe(self._service.explanation, selection, order.order_id),
                    earlier=earlier_seller)

    def action(self, scope: dict, kind: str, rank: int = 1, earlier=None) -> dict:
        selection = self._selection(scope)
        if kind == "brief":
            try:
                briefing = generate(packet(self._service, selection), Fake())
            except Missing:
                raise Unavailable("The selected morning is unavailable. Reload the morning list.") from None
            limitations = list(briefing.limitations)
            if briefing.fallback_reason:
                limitations.append(f"Showing the local evidence fallback ({briefing.fallback_reason}).")
            return _result("ok" if briefing.source == "fake" else "partial",
                           findings=briefing.findings, limitations=limitations)
        if kind == "summary":
            return self._investigate(selection, "get_morning_summary", {}, "Summarize this morning.")
        if kind == "capacity":
            return self._investigate(selection, "simulate_capacity", {"capacity": 50},
                                     "What changes at 50 slots?")
        if kind not in {*_ORDER_TOOLS, "details", "trend"}:
            raise Unavailable("This investigation is unavailable.")
        try:
            row = self._selected(selection, rank)
        except Missing:
            if kind == "details":
                raise Unavailable("Select an order within the current queue.") from None
            return _result("clarify", limitations=["Select an order within the current queue."])
        if kind == "details":
            return self._details(selection, row, earlier)
        if kind == "trend":
            earlier_day = _earlier_day(selection, earlier)
            if row.seller_id is None or earlier_day is None:
                return _result("clarify", limitations=[
                    "Select an order with a representative seller and a morning 1 to 366 days earlier."
                ])
            return self._investigate(selection, "compare_time_periods",
                                     {"seller": "S1", "earlier": earlier_day.isoformat()},
                                     f"How has S1 changed since {earlier_day.isoformat()}?",
                                     seller_id=row.seller_id)
        alias = f"O{rank}"
        arguments = {"orders": [alias]} if kind == "draft" else {"order": alias}
        question = _policy_question(row) if kind == "policy" else f"Review {alias}."
        return self._investigate(selection, _ORDER_TOOLS[kind], arguments, question, order=alias)

    def _investigate(self, selection, tool, arguments, question, *, order=None, seller_id=None):
        sellers = {} if seller_id is None else {"S1": seller_id}
        tools = Tools(self._service, selection, sellers=sellers, allowed={tool})
        replay = Replay([{"calls": [{"name": tool, "arguments": arguments}]}, {"cite": ["T1"]}])
        answer = investigate(tools, replay, question, order=order, seller="S1" if sellers else None)
        return _result(answer.status, findings=answer.findings, limitations=answer.limitations,
                       calls=answer.calls, draft=answer.draft)


def _earlier_day(selection: Selection, earlier: str | None) -> date | None:
    if not isinstance(earlier, str):
        return None
    try:
        day = date.fromisoformat(earlier)
    except ValueError:
        return None
    if day.isoformat() != earlier or not 1 <= (selection.cutoff.date() - day).days <= 366:
        return None
    return day


def _policy_question(row: Order) -> str:
    if row.ambiguous or row.seller_count != 1 or row.approved_at is None:
        return "Ambiguous handoff"
    if row.handoff_at is not None:
        return "Carrier handoff recorded"
    return "Approved but no handoff recorded"
