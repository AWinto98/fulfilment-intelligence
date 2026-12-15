"""Small caller-owned alias memory, never a transcript or identifier lookup."""
from collections.abc import Callable
import math
import time
from typing import Literal

from pydantic import ValidationError

from .tools import OrderRef, SellerRef, Tools


class Clarify(ValueError):
    """The caller must supply an explicit, unambiguous alias."""


class Session:
    """Keep at most one order and seller within the current application scope.

    Aliases expire after ``ttl_seconds`` (at most one hour); follow-ups do not
    extend their lifetime. Create a separate Session for each caller. Selecting
    a different subject clears the other remembered alias, whose relationship
    to the new selection is unknown. Only explicit selections bind aliases.
    """

    def __init__(self, ttl_seconds: float = 300, *, clock: Callable[[], float] = time.monotonic):
        if (isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float))
                or not math.isfinite(ttl_seconds) or not 0 < ttl_seconds <= 3600):
            raise ValueError("Session TTL must be finite and greater than 0, at most 3600 seconds")
        self._ttl = ttl_seconds
        self._clock = clock
        self._scope = None
        self._service = None
        self._subjects: dict[str, tuple[str, float]] = {}

    def resolve(
        self, tools: Tools, *, order: str | None = None, seller: str | None = None,
        follow_up: Literal["order", "seller"] | None = None,
    ) -> dict[str, str]:
        """Validate explicit aliases and resolve a requested follow-up locally.

        Empty arguments return an empty mapping. A missing or ambiguous
        follow-up, malformed alias, unbound seller or order outside capacity
        raises Clarify. This method never queries the service or infers sellers
        from orders. Invalid requests cannot introduce remembered aliases.
        """
        scope = (tools.selection.model_dump_json(), frozenset(tools.allowed), dict(tools.sellers))
        if tools.service is not self._service or scope != self._scope:
            self._subjects.clear()
            self._scope, self._service = scope, tools.service
        now = self._clock()
        self._subjects = {key: value for key, value in self._subjects.items() if now < value[1]}
        if follow_up is not None and follow_up not in ("order", "seller"):
            raise Clarify("Specify whether the follow-up refers to an order or seller")

        explicit = {}
        try:
            if order is not None:
                alias = OrderRef.model_validate({"order": order}, strict=True).order
                if int(alias[1:]) > tools.selection.capacity:
                    raise Clarify("Choose an order alias within the current queue capacity")
                explicit["order"] = alias
            if seller is not None:
                alias = SellerRef.model_validate({"seller": seller}, strict=True).seller
                if alias not in tools.sellers:
                    raise Clarify("Choose a seller alias bound in the current scope")
                explicit["seller"] = alias
        except ValidationError:
            raise Clarify("Specify a single valid order or seller alias") from None

        # Do not carry a seller across an order switch (or the reverse).
        changed = any(self._subjects.get(key, (None,))[0] != alias for key, alias in explicit.items())
        remembered = {} if changed else dict(self._subjects)
        remembered.update({key: (alias, now + self._ttl) for key, alias in explicit.items()})
        resolved = dict(explicit)
        if follow_up is not None:
            if follow_up not in remembered:
                raise Clarify(f"Select an explicit {follow_up} alias for this follow-up")
            resolved[follow_up] = remembered[follow_up][0]
        self._subjects = remembered
        return resolved
