"""OpenAI-compatible QA model calls retry bounded transient and malformed responses."""

from __future__ import annotations

import json

import httpx
import pytest

from question_pipeline.qa.llm import ModelError, OpenAICompatibleModel


def response(request: httpx.Request, content: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        request=request,
        json={"choices": [{"message": {"content": content}}]},
    )


def test_malformed_json_is_retried_then_returned() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return response(request, "not json" if calls == 1 else json.dumps({"ok": True}))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    model = OpenAICompatibleModel(
        model="demo", api_key="secret", client=client, max_retries=1
    )
    result = model.complete_json("system", "user")
    assert result.data == {"ok": True} and result.attempts == 2 and calls == 2
    assert "secret" not in json.dumps(result.data)
    client.close()


@pytest.mark.parametrize("kind", ["server", "timeout"])
def test_retry_exhaustion_is_bounded(kind: str) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if kind == "timeout":
            raise httpx.ReadTimeout("late", request=request)
        return httpx.Response(503, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    model = OpenAICompatibleModel(
        model="demo", api_key="secret", client=client, max_retries=1
    )
    with pytest.raises(ModelError, match="2 attempt"):
        model.complete_json("system", "user")
    assert calls == 2
    client.close()


def test_nonretryable_client_error_stops_immediately() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    model = OpenAICompatibleModel(
        model="demo", api_key="secret", client=client, max_retries=3
    )
    with pytest.raises(ModelError):
        model.complete_json("system", "user")
    assert calls == 1
    client.close()
