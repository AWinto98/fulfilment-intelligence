"""Bounded in-process operational counters; never retain request content."""
import logging
from threading import Lock

LOGGER = logging.getLogger("uvicorn.error.gateway")


class Monitor:
    def __init__(self):
        self._lock = Lock()
        self._requests = self._errors = self._fallbacks = 0
        self._duration_ms = 0.0

    def record(self, request_id: str, route: str, status: int, duration_ms: float,
               fallbacks: int = 0) -> None:
        # All fields originate in the gateway, never in headers, URLs or bodies.
        route = route if route in {"workspace", "ready"} else "other"
        with self._lock:
            self._requests += 1
            self._errors += int(status >= 400)
            self._fallbacks += fallbacks
            self._duration_ms += duration_ms
            aggregate = self._snapshot()
        LOGGER.info("gateway request_id=%s route=%s status=%d duration_ms=%.3f "
                    "requests=%d error_rate=%.6f fallbacks=%d", request_id, route, status,
                    duration_ms, aggregate["requests"], aggregate["error_rate"],
                    aggregate["fallbacks"])

    def _snapshot(self) -> dict:
        return dict(requests=self._requests, errors=self._errors,
                    error_rate=self._errors / self._requests if self._requests else 0.0,
                    duration_ms=self._duration_ms, fallbacks=self._fallbacks)

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot()
