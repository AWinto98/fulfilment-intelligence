"""Same-origin workspace gateway for the local React frontend."""
import logging
from datetime import datetime
import os
from pathlib import Path
import re
from time import perf_counter
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, field_validator

from app import backend, state
from app.monitor import Monitor
from fulfilment.ai.evidence import Fact
from fulfilment.api.contracts import (
    Comparison, Contract, Explanation, Order, Selection, Seller, Strategy, Summary, Unavailable,
)

Mode = Literal["demo", "history"]
Action = Literal["details", "brief", "policy", "draft", "order", "trend", "capacity", "summary"]
Signature = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Rank = Annotated[int, Field(strict=True, ge=1, le=500)]
PORTS = {"demo": "DEMO_PORT", "history": "HISTORY_PORT"}
MORNING_ACTIONS = {"brief", "summary", "capacity"}
DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
HOST = re.compile(r"(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?", re.IGNORECASE)
LOGGER = logging.getLogger(__name__)


class WorkspaceScope(Selection):
    strategy: Strategy
    capacity: Annotated[int, Field(strict=True, ge=1, le=500)]

    @field_validator("cutoff", mode="before")
    @classmethod
    def morning_wall_time(cls, value: str) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Expected a dataset wall-time timestamp")
        cutoff = datetime.fromisoformat(value)
        if cutoff.isoformat(timespec="seconds") != value:
            raise ValueError("Expected a wall-time timestamp at whole-second precision")
        return cutoff


class WorkspaceRequest(Contract):
    mode: Mode
    scope: WorkspaceScope | None = None
    switch_run: Literal[True] | None = None
    signature: Signature | None = None
    action: Action | None = None
    rank: Rank | None = None
    earlier: Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")] | None = None


class Details(Contract):
    seller: Seller | None
    explanation: Explanation | Unavailable | None
    earlier: Seller | None


class Evidence(Contract):
    status: Literal["ok", "partial", "clarify"]
    findings: list[Fact]
    limitations: list[str]
    calls: list[str]
    draft: bool


class Evaluation(Contract):
    A: dict[str, tuple[int, int]]
    B: dict[str, tuple[int, int]]
    C: dict[str, tuple[int, int]]
    D: dict[str, tuple[int, int]]


class Workspace(Contract):
    orders: list[Order]
    summary: Summary
    comparison: Comparison
    other: list[str]
    source: Literal["Synthetic demo", "Historical replay"]
    available_modes: list[Mode]
    dates: list[str]
    runs: list[str]
    earlierDates: list[str]
    scope: WorkspaceScope
    signature: Signature
    evaluation: Evaluation | None
    result: Details | Evidence | None


class WorkspaceError(Contract):
    detail: str


class Readiness(Contract):
    status: Literal["ready", "not_ready"]
    services: dict[Mode, Literal["ready", "unavailable"]]
    frontend: Literal["ready", "unavailable"]
    optional: dict[Literal["evaluation"], Literal["ready", "unavailable"]]


class _ModeClient(backend.Client):
    def __init__(self, origin: str, mode: Mode):
        super().__init__(origin)
        self.mode = mode

    def runs(self) -> list[dict]:
        runs = super().runs()
        if self.mode == "demo":
            valid = all(run["run_id"] == "demo" and run["source"] == "synthetic"
                        and run["feature_hash"] == "demo-v1" and run["capacity"] == 100
                        and run["reentry"] == "daily" for run in runs)
        else:
            valid = all(re.fullmatch(r"[0-9a-f]{64}", run["source"]) for run in runs)
        if not valid:
            raise HTTPException(503, "The local service returned a different dataset mode.")
        return runs


def _configured_clients() -> dict[Mode, _ModeClient]:
    clients = {}
    for mode, name in PORTS.items():
        value = os.environ.get(name)
        if not value:
            continue
        if not re.fullmatch(r"[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
            raise ValueError(f"{name} must be a local TCP port between 1 and 65535.")
        clients[mode] = _ModeClient(f"http://127.0.0.1:{int(value)}", mode)
    return clients


def _selection(client: _ModeClient, body: WorkspaceRequest) -> dict:
    scope = body.scope.model_dump(mode="json") if body.scope else None
    if body.action and (scope is None or body.signature is None):
        raise HTTPException(409, "Reload the workspace before requesting evidence.")
    snapshot = state.build(client, {"scope": scope} if scope else {}, {})
    if "error" in snapshot:
        raise HTTPException(503, snapshot["error"])
    # Runs can span disjoint dates. Only explicit run changes may resolve a
    # different morning, never an action against an existing selection.
    if body.switch_run and scope and not body.action and snapshot["scope"]["run_id"] == scope["run_id"]:
        scope["cutoff"] = snapshot["scope"]["cutoff"]
    if scope is not None and snapshot["scope"] != scope:
        raise HTTPException(409 if body.action else 422, "Select an available run and morning.")
    selection = WorkspaceScope.model_validate(snapshot["scope"])
    snapshot["earlierDates"] = [
        day for day in snapshot["earlierDates"] if backend._earlier_day(selection, day) is not None
    ]
    return snapshot


def _action_result(client: _ModeClient, body: WorkspaceRequest, snapshot: dict) -> dict | None:
    if body.action and body.signature != snapshot["signature"]:
        raise HTTPException(409, "The workspace changed. Reload it before requesting evidence.")
    if body.rank is not None and body.rank > len(snapshot["orders"]):
        raise HTTPException(422, "Select an order within the current queue.")
    if body.earlier is not None and body.earlier not in snapshot["earlierDates"]:
        raise HTTPException(422, "Select an available earlier morning.")
    if body.action is None:
        return None
    if body.action not in MORNING_ACTIONS and body.rank is None:
        raise HTTPException(422, "Select an order within the current queue.")
    days = snapshot["earlierDates"]
    result = client.action(snapshot["scope"], body.action, rank=body.rank or 1,
                           earlier=body.earlier or (days[-1] if days else None))
    if _selection(client, body)["signature"] != snapshot["signature"]:
        raise HTTPException(409, "The workspace changed. Reload it before requesting evidence.")
    return result


def create_app() -> FastAPI:
    clients = _configured_clients()
    app = FastAPI(title="Local fulfilment workspace", docs_url=None, redoc_url=None)
    app.state.monitor = Monitor()

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        request_id = uuid4().hex
        started = perf_counter()
        request.state.fallbacks = 0
        hosts = request.headers.getlist("host")
        host = HOST.fullmatch(hosts[0]) if len(hosts) == 1 else None
        if not host or (host[1] and not 1 <= int(host[1]) <= 65535):
            response = JSONResponse({"detail": "Use a loopback workspace address."}, status_code=400)
        elif (request.method == "POST"
              and request.headers.getlist("origin") != [f"http://{hosts[0]}"]):
            response = JSONResponse({"detail": "Open the workspace on the same local origin."}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = request_id
        route = {"/workspace": "workspace", "/ready": "ready"}.get(request.url.path, "other")
        app.state.monitor.record(request_id, route, response.status_code,
                                 (perf_counter() - started) * 1000, request.state.fallbacks)
        return response

    @app.get("/ready", operation_id="readiness", response_model=Readiness,
             responses={503: {"model": Readiness}})
    def readiness():
        services = {}
        for mode, client in clients.items():
            try:
                snapshot = _selection(client, WorkspaceRequest(mode=mode))
                fields = {key: snapshot[key] for key in Workspace.model_fields if key in snapshot}
                Workspace.model_validate(dict(fields, available_modes=list(clients), result=None))
                services[mode] = "ready"
            except Exception:
                services[mode] = "unavailable"
        frontend = "ready" if all((DIST / name).is_file() for name in (
            "index.html", "workspace.js", "workspace.css")) else "unavailable"
        ready = bool(services) and all(value == "ready" for value in services.values()) and frontend == "ready"
        result = Readiness(status="ready" if ready else "not_ready", services=services,
                           frontend=frontend, optional={"evaluation": "ready" if state.evaluation() else "unavailable"})
        return JSONResponse(result.model_dump(mode="json"), status_code=200 if ready else 503)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse({"detail": "Check the workspace selection and try again."}, status_code=422)

    @app.post("/workspace", operation_id="workspace", response_model=Workspace,
              responses={code: {"model": WorkspaceError} for code in (400, 403, 409, 422, 500, 503)})
    def workspace(body: WorkspaceRequest, request: Request) -> Workspace:
        client = clients.get(body.mode)
        if client is None:
            raise HTTPException(503, "This dataset mode is unavailable. Start its local service.")
        try:
            snapshot = _selection(client, body)
            result = _action_result(client, body, snapshot)
            if result:
                explanation = result.get("explanation")
                request.state.fallbacks = int(
                    result.get("status") in {"partial", "clarify"}
                    or (isinstance(explanation, dict) and explanation.get("status") == "unavailable"))
            fields = {key: snapshot[key] for key in Workspace.model_fields if key in snapshot}
            return Workspace.model_validate(dict(fields, available_modes=list(clients), result=result))
        except HTTPException:
            raise
        except backend.Unavailable:
            raise HTTPException(503, "The workspace data is unavailable. Check the local service and retry.") from None
        except Exception:
            LOGGER.error("Workspace request failed")
            raise HTTPException(500, "The workspace could not complete this request. Reload and retry.") from None

    if DIST.is_dir():
        app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
    return app
