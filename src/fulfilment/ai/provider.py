"""Small provider boundary; importing this module never loads or calls an SDK."""

from dataclasses import dataclass
import importlib
import math
import os
from typing import Literal, Protocol


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Transient(Exception):
    """A temporary provider failure; the caller owns any bounded retry."""


class Unavailable(Exception):
    """The provider cannot serve the request with the current configuration."""


class Provider(Protocol):
    source: Literal["fake", "openai"]

    def complete(
        self, instructions: str, data: str, *, timeout: float, max_tokens: int
    ) -> Reply: ...


class OpenAIProvider:
    """Explicit opt-in Responses adapter with no SDK-level retries.

    The model must be chosen by the caller. Credentials may be passed explicitly
    or read from OPENAI_API_KEY. Construction does not send a request. A normal
    request returns only text and usage, never raw SDK objects or error bodies.
    """

    source: Literal["openai"] = "openai"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
    ) -> None:
        if not isinstance(model, str) or not model.strip():
            raise Unavailable("An OpenAI model must be configured")
        self._model = model
        self._api_key = api_key
        self._client = None
        self._sdk = None

    def _configure(self) -> None:
        if self._client is not None:
            return
        key = self._api_key if self._api_key is not None else os.environ.get("OPENAI_API_KEY")
        if not isinstance(key, str) or not key.strip():
            raise Unavailable("OpenAI credentials are unavailable")
        try:
            sdk = importlib.import_module("openai")
        except ImportError:
            raise Unavailable("The optional OpenAI SDK is unavailable") from None
        try:
            self._client = sdk.OpenAI(
                api_key=key, base_url="https://api.openai.com/v1", max_retries=0
            )
        except (sdk.OpenAIError, ValueError, TypeError):
            raise Unavailable("The OpenAI client could not be configured") from None
        self._sdk = sdk

    def complete(
        self, instructions: str, data: str, *, timeout: float, max_tokens: int
    ) -> Reply:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("timeout must be finite and positive")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        if type(max_tokens) is not int or max_tokens <= 0:
            raise ValueError("max_tokens must be a positive integer")
        self._configure()
        sdk = self._sdk
        try:
            result = self._client.responses.create(
                model=self._model,
                instructions=instructions,
                input=data,
                max_output_tokens=max_tokens,
                timeout=timeout,
                store=False,
            )
        except sdk.APITimeoutError:
            raise TimeoutError("OpenAI request timed out") from None
        except sdk.APIConnectionError:
            raise Transient("OpenAI connection failed") from None
        except sdk.APIStatusError as exc:
            if exc.status_code in (408, 409, 429) or exc.status_code >= 500:
                raise Transient("OpenAI temporarily unavailable") from None
            raise Unavailable("OpenAI request unavailable") from None
        except sdk.OpenAIError:
            raise Unavailable("OpenAI request failed") from None
        text = getattr(result, "output_text", None)
        if not isinstance(text, str):
            raise Unavailable("OpenAI response text unavailable")
        usage = getattr(result, "usage", None)
        return Reply(
            text=text,
            input_tokens=_tokens(usage, "input_tokens"),
            output_tokens=_tokens(usage, "output_tokens"),
        )


def _tokens(usage: object, name: str) -> int | None:
    value = getattr(usage, name, None)
    return value if type(value) is int and value >= 0 else None
