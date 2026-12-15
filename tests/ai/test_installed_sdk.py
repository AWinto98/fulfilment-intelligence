"""Optional contract check against the installed client, with HTTP intercepted."""
import json

import pytest

from fulfilment.ai.provider import OpenAIProvider, Reply


def test_installed_sdk_offline(monkeypatch):
    sdk = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    constructor = sdk.OpenAI

    def respond(request):
        assert request.url.path == "/v1/responses"
        data = json.loads(request.content)
        assert data == dict(model="mock", input="{}", instructions="test",
                            max_output_tokens=256, store=False)
        return httpx.Response(200, json={
            "id": "resp_fixture", "object": "response", "created_at": 1,
            "model": "mock", "status": "completed",
            "output": [{"type": "message", "id": "msg_fixture", "role": "assistant",
                        "status": "completed", "content": [
                            {"type": "output_text", "text": "{}", "annotations": []}]}],
            "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(sdk, "OpenAI", lambda **kw: constructor(http_client=client, **kw))
        provider = OpenAIProvider(model="mock", api_key="synthetic")
        assert provider.complete("test", "{}", timeout=2, max_tokens=256) == Reply("{}", 10, 2)
