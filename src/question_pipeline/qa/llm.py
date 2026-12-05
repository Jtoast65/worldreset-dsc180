"""Small structured-JSON model boundary for the QA pipeline."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class ModelError(RuntimeError):
    """A model call failed or did not return the promised JSON shape."""


@dataclass(frozen=True)
class ModelResponse:
    data: Any
    raw: str
    attempts: int


class JSONModel(Protocol):
    """One model capable of returning a JSON value for a prompt."""

    @property
    def model_name(self) -> str: ...

    @property
    def temperature(self) -> float: ...

    def complete_json(self, system: str, user: str) -> ModelResponse: ...


class OpenAICompatibleModel:
    """OpenAI-compatible ``/chat/completions`` JSON mode, configured from the environment."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        temperature: float = 0.2,
        timeout: float = 60.0,
        max_retries: int = 2,
        client: httpx.Client | None = None,
    ) -> None:
        if not model or not api_key:
            raise ValueError("an OpenAI-compatible model and API key are required")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        self._model = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._temperature = temperature
        self._timeout = timeout
        self._max_retries = max_retries
        self._client = client

    @classmethod
    def from_env(cls) -> OpenAICompatibleModel:
        """Build from ``QUESTION_LLM_*`` variables without logging the key."""
        model = os.environ.get("QUESTION_LLM_MODEL", "")
        api_key = os.environ.get("QUESTION_LLM_API_KEY", "")
        base_url = os.environ.get("QUESTION_LLM_BASE_URL", "https://api.openai.com/v1")
        return cls(model=model, api_key=api_key, base_url=base_url)

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def temperature(self) -> float:
        return self._temperature

    def complete_json(self, system: str, user: str) -> ModelResponse:
        request = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self._temperature,
            "response_format": {"type": "json_object"},
        }
        last_error: Exception | None = None
        owned = self._client is None
        client = self._client or httpx.Client(timeout=self._timeout)
        try:
            for attempt in range(1, self._max_retries + 2):
                try:
                    response = client.post(
                        f"{self._base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        json=request,
                        timeout=self._timeout,
                    )
                    if response.status_code == 429 or response.status_code >= 500:
                        raise httpx.HTTPStatusError(
                            "retryable model response", request=response.request, response=response
                        )
                    response.raise_for_status()
                    envelope = response.json()
                    raw = envelope["choices"][0]["message"]["content"]
                    if not isinstance(raw, str):
                        raise TypeError("model message content is not text")
                    return ModelResponse(json.loads(raw), raw, attempt)
                except (httpx.HTTPError, json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
                    last_error = error
                    retryable = not isinstance(error, httpx.HTTPStatusError) or (
                        error.response.status_code == 429 or error.response.status_code >= 500
                    )
                    if attempt > self._max_retries or not retryable:
                        break
                    time.sleep(0.1 * (2 ** (attempt - 1)))
        finally:
            if owned:
                client.close()
        raise ModelError(
            f"model did not return valid JSON after {self._max_retries + 1} attempt(s): {last_error}"
        ) from last_error


class FakeJSONModel:
    """Deterministic no-network model for tests and local pipeline demonstrations."""

    def __init__(
        self,
        responses: list[Any] | None = None,
        *,
        handler: Callable[[str, str], Any] | None = None,
        model_name: str = "fake-json-model",
        temperature: float = 0.0,
    ) -> None:
        if responses is not None and handler is not None:
            raise ValueError("give fake responses or a handler, not both")
        self.responses = list(responses or [])
        self.handler = handler
        self._model_name = model_name
        self._temperature = temperature
        self.calls: list[tuple[str, str]] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def temperature(self) -> float:
        return self._temperature

    def complete_json(self, system: str, user: str) -> ModelResponse:
        self.calls.append((system, user))
        if self.handler is not None:
            value = self.handler(system, user)
        elif self.responses:
            value = self.responses.pop(0)
        else:
            raise ModelError("fake model has no response left")
        if isinstance(value, Exception):
            raise value
        if isinstance(value, ModelResponse):
            return value
        if not isinstance(value, (Mapping, list)):
            raise ModelError("fake model responses must be JSON objects or lists")
        return ModelResponse(value, json.dumps(value, ensure_ascii=False), 1)
