"""Local, read-only operational API. Optional offline briefings. No outcomes."""
from datetime import datetime
import logging
import os
from pathlib import Path
from time import perf_counter
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from fulfilment.ai.briefing import Briefing, Fake, generate
from fulfilment.ai.evidence import packet
from fulfilment.ai.provider import Provider
from .contracts import (Capacity, Comparison, Error, Explanation, Identifier, Morning, Order,
                        Page, Queue, Run, Scope, Selection, Seller, Strategy, Summary, Unavailable)
from .database import Database
from .service import Missing, Service, explanations

logger = logging.getLogger("uvicorn.error.fulfilment")
Cutoff = Annotated[str, Query(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$",
                              description="Dataset wall time without timezone, e.g. 2018-05-01T09:00:00")]


def context(run_id: Identifier, cutoff: Cutoff):
    try:
        return Scope(run_id=run_id, cutoff=datetime.strptime(cutoff, "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        raise HTTPException(422) from None


Context = Annotated[Scope, Depends(context)]


def selection(scope: Context, strategy: Strategy = "deadline", capacity: Capacity = 100):
    return Selection(**scope.model_dump(), strategy=strategy, capacity=capacity)


def page(offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
         limit: Annotated[int, Query(ge=1, le=100)] = 50):
    return Page(offset=offset, limit=limit)


Selected = Annotated[Selection, Depends(selection)]
Pagination = Annotated[Page, Depends(page)]


def configured():
    backend = os.getenv("API_BACKEND", "sqlite")
    if backend not in ("sqlite", "postgres"):
        raise ValueError("Unknown API_BACKEND")
    path = Path(os.getenv("API_SQLITE", "artifacts/api/demo.sqlite")) if backend == "sqlite" else None
    cache = os.getenv("API_EXPLANATIONS")
    lookup = explanations(Path(cache) if cache else None, Path(os.getenv("API_MODEL", "artifacts/ml/v1")))
    return Service(Database(path), lookup)


def error(request, status, code, message):
    body = Error(code=code, message=message, request_id=request.state.request_id)
    return JSONResponse(status_code=status, content=body.model_dump())


def create_app(service: Service | None = None, *, briefing_provider: Provider | None = None):
    service = service or configured()
    if briefing_provider is None and os.getenv("API_BRIEFINGS") == "fake":
        briefing_provider = Fake()
    app = FastAPI(title="Fulfilment operations", version="1.0", docs_url=None, redoc_url=None,
                  responses={code: {"model": Error} for code in (404, 422, 503)})

    @app.middleware("http")
    async def trace(request: Request, call_next):
        started = perf_counter()
        request.state.request_id = uuid4().hex
        try:
            response = await call_next(request)
        except Exception:
            # Never include driver messages, server paths, identifiers or query values.
            response = error(request, 503, "unavailable", "Operational data unavailable.")
        ms = (perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Server-Timing"] = f"app;dur={ms:.3f}"
        response.headers["Cache-Control"] = "no-store"
        route = getattr(request.scope.get("route"), "path", "unmatched")
        logger.info("request_id=%s route=%s status=%s elapsed_ms=%.3f",
                    request.state.request_id, route, response.status_code, ms)
        return response

    @app.exception_handler(Missing)
    async def missing(request, exc):
        return error(request, 404, "unknown_" + str(exc), "Unknown " + str(exc) + " for this request.")

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(request, 422, "invalid_request", "Check identifiers, cutoff, strategy and bounds.")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 422:
            return await invalid(request, exc)
        if exc.status_code == 503:
            return error(request, 503, "unavailable", "Operational data unavailable.")
        return error(request, exc.status_code, "unsupported", "Unknown route or unsupported method.")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        if not service.ready():
            raise HTTPException(503)
        return {"status": "ready"}

    @app.get("/v1/runs")
    def runs(paging: Pagination) -> list[Run]:
        return service.runs(paging)

    @app.get("/v1/mornings")
    def mornings(run_id: Identifier, paging: Pagination) -> list[Morning]:
        return service.mornings(run_id, paging)

    @app.get("/v1/summary")
    def summary(query: Selected) -> Summary:
        return service.summary(query)

    @app.get("/v1/queue")
    def queue(query: Selected, paging: Pagination) -> Queue:
        return service.queue(query, paging)

    @app.get("/v1/orders/{order_id}")
    def order(order_id: Identifier, scope: Context, strategy: Strategy = "deadline") -> Order:
        return service.order(Selection(**scope.model_dump(), strategy=strategy), order_id)

    @app.get("/v1/sellers/{seller_id}")
    def seller(seller_id: Identifier, scope: Context) -> Seller:
        return service.seller(scope, seller_id)

    @app.get("/v1/orders/{order_id}/explanation")
    def explanation(order_id: Identifier, scope: Context, strategy: Strategy = "deadline") -> Explanation | Unavailable:
        return service.explanation(Selection(**scope.model_dump(), strategy=strategy), order_id)

    @app.get("/v1/capacity-comparison")
    def comparison(scope: Context, capacity: Capacity = 100) -> Comparison:
        return service.comparison(Selection(**scope.model_dump(), capacity=capacity))

    if briefing_provider is not None:
        @app.post("/v1/briefing")
        def briefing(query: Selected, order_id: Identifier | None = None) -> Briefing:
            return generate(packet(service, query, order_id), briefing_provider)

    return app
