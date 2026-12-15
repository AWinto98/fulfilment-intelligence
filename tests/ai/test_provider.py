"""Offline adapter checks: no credentials or external transport are used."""

import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fulfilment.ai.provider import OpenAIProvider, Reply, Transient, Unavailable


class SDKError(Exception):
    pass


class ConnectionError(SDKError):
    pass


class RequestTimeout(ConnectionError):
    pass


class StatusError(SDKError):
    def __init__(self, code):
        super().__init__("sensitive error body")
        self.status_code = code


@pytest.fixture
def sdk(monkeypatch):
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock()))
    module = SimpleNamespace(
        OpenAI=Mock(return_value=client),
        OpenAIError=SDKError,
        APITimeoutError=RequestTimeout,
        APIConnectionError=ConnectionError,
        APIStatusError=StatusError,
    )
    monkeypatch.setitem(__import__("sys").modules, "openai", module)
    return module, client


def complete(provider):
    return provider.complete("trusted instructions", "synthetic packet", timeout=1.5, max_tokens=120)


def test_request_contract_and_usage(sdk, monkeypatch):
    module, client = sdk
    monkeypatch.setenv("OPENAI_BASE_URL", "https://untrusted.invalid")
    client.responses.create.return_value = SimpleNamespace(
        output_text='{"findings":[]}',
        usage=SimpleNamespace(input_tokens=31, output_tokens=8),
    )
    provider = OpenAIProvider(model="configured-model", api_key="synthetic-key")
    module.OpenAI.assert_not_called()
    assert provider.source == "openai"
    assert complete(provider) == Reply('{"findings":[]}', 31, 8)
    module.OpenAI.assert_called_once_with(
        api_key="synthetic-key", base_url="https://api.openai.com/v1", max_retries=0
    )
    client.responses.create.assert_called_once_with(
        model="configured-model", instructions="trusted instructions",
        input="synthetic packet", timeout=1.5, max_output_tokens=120, store=False,
    )
    complete(provider)
    assert module.OpenAI.call_count == 1


@pytest.mark.parametrize("usage, expected", [
    (None, (None, None)),
    (SimpleNamespace(input_tokens=0, output_tokens=0), (0, 0)),
    (SimpleNamespace(input_tokens=-1, output_tokens=True), (None, None)),
    (SimpleNamespace(input_tokens="4", output_tokens=3), (None, 3)),
])
def test_usage_is_optional_and_never_fabricated(sdk, usage, expected):
    _, client = sdk
    client.responses.create.return_value = SimpleNamespace(output_text="", usage=usage)
    reply = complete(OpenAIProvider(model="configured", api_key="synthetic"))
    assert (reply.input_tokens, reply.output_tokens) == expected
    assert reply.text == ""


@pytest.mark.parametrize("error, mapped", [
    (RequestTimeout("sensitive timeout"), TimeoutError),
    (ConnectionError("sensitive connection"), Transient),
    *[(StatusError(code), Transient) for code in (408, 409, 429, 500, 503)],
    *[(StatusError(code), Unavailable) for code in (400, 401, 403, 404, 422)],
    (SDKError("sensitive SDK message"), Unavailable),
])
def test_sanitized_error_mapping_without_retry(sdk, error, mapped):
    _, client = sdk
    client.responses.create.side_effect = error
    with pytest.raises(mapped) as caught:
        complete(OpenAIProvider(model="configured", api_key="synthetic"))
    assert "sensitive" not in str(caught.value)
    assert caught.value.__suppress_context__
    assert client.responses.create.call_count == 1


def test_missing_key_fails_at_completion(sdk, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    provider = OpenAIProvider(model="configured")
    with pytest.raises(Unavailable, match="credentials"):
        complete(provider)
    sdk[0].OpenAI.assert_not_called()


def test_environment_key_is_read_on_completion(sdk, monkeypatch):
    provider = OpenAIProvider(model="configured")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-env-key")
    sdk[1].responses.create.return_value = SimpleNamespace(output_text="{}")
    complete(provider)
    assert sdk[0].OpenAI.call_args.kwargs["api_key"] == "synthetic-env-key"


def test_missing_sdk_fails_at_completion(monkeypatch):
    provider = OpenAIProvider(model="configured", api_key="synthetic")
    monkeypatch.setattr(importlib, "import_module", Mock(side_effect=ImportError("missing")))
    with pytest.raises(Unavailable, match="SDK"):
        complete(provider)


def test_client_configuration_failure_is_sanitized(sdk):
    sdk[0].OpenAI.side_effect = SDKError("sensitive key")
    with pytest.raises(Unavailable, match="configured") as caught:
        complete(OpenAIProvider(model="configured", api_key="synthetic"))
    assert "sensitive" not in str(caught.value)


@pytest.mark.parametrize("text", [None, 2, {}, []])
def test_missing_or_nontext_output_is_unavailable(sdk, text):
    sdk[1].responses.create.return_value = SimpleNamespace(output_text=text)
    with pytest.raises(Unavailable, match="text"):
        complete(OpenAIProvider(model="configured", api_key="synthetic"))


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True, "1"])
def test_timeout_must_be_bounded_before_client_creation(sdk, timeout):
    provider = OpenAIProvider(model="configured", api_key="synthetic")
    with pytest.raises(ValueError):
        provider.complete("instructions", "data", timeout=timeout, max_tokens=12)
    sdk[0].OpenAI.assert_not_called()


@pytest.mark.parametrize("max_tokens", [0, -1, 1.5, True, "12"])
def test_output_limit_is_positive_integer(sdk, max_tokens):
    provider = OpenAIProvider(model="configured", api_key="synthetic")
    with pytest.raises(ValueError):
        provider.complete("instructions", "data", timeout=1, max_tokens=max_tokens)
    sdk[0].OpenAI.assert_not_called()


@pytest.mark.parametrize("model", ["", " ", None])
def test_model_must_be_explicit(model):
    with pytest.raises(Unavailable, match="model"):
        OpenAIProvider(model=model)
