"""Calls a model through any OpenAI-compatible chat completions endpoint: Llama (Ollama, vLLM,
llama.cpp server), ChatGPT (OpenAI) and Gemini (Google's OpenAI-compatible endpoint).
Only the fields this service needs are sent and read."""
import os
import re

import httpx

from .errors import ProviderError

# Tests replace this to answer requests without a network
DEFAULT_TRANSPORT: httpx.AsyncBaseTransport | None = None

# Gemini answers a bad key with 400 ("Please pass a valid API key" / API_KEY_INVALID), not 401
_KEY_ERROR = re.compile(r"valid api key|api[_ ]key[_ ]invalid|api key not valid", re.I)


def _failure(response: httpx.Response) -> ProviderError:
    """A failed response as a ProviderError, treating key errors as 401 without keeping the body."""
    if response.status_code in (401, 403):
        return ProviderError(response.status_code, f"Endpoint answered {response.status_code}")
    text = response.text or ""
    if response.status_code == 400 and _KEY_ERROR.search(text):
        return ProviderError(401, "Endpoint rejected the API key")
    detail = f": {text[:300]}" if text else ""
    return ProviderError(response.status_code, f"Endpoint answered {response.status_code}{detail}")


class LlamaClient:
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_s: float | None = None,
        # Some hosted models only accept their default temperature: pass None to leave it out
        temperature: float | None = 0.2,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = (base_url or os.environ.get("LLAMA_BASE_URL") or "http://localhost:11434/v1").rstrip("/")
        self.model = model or os.environ.get("LLAMA_MODEL") or "llama3.2:3b"
        self.api_key = api_key if api_key is not None else os.environ.get("LLAMA_API_KEY", "")
        self.timeout_s = timeout_s if timeout_s is not None else float(os.environ.get("LLAMA_TIMEOUT_SECONDS") or 60)
        self.temperature = temperature
        self.transport = transport

    def _http(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=self.transport or DEFAULT_TRANSPORT)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    async def chat(self, messages: list, tools: list) -> dict:
        body = {"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto"}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        async with self._http(self.timeout_s) as http:
            response = await http.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
        # Key errors don't keep the body: some providers echo part of the key
        if response.is_error:
            raise _failure(response)
        data = response.json()
        choices = data.get("choices") if isinstance(data, dict) else None
        message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise RuntimeError("Llama endpoint returned no message")
        return message

    async def verify(self) -> bool:
        """Checks the key without spending tokens: lists the models the key can use."""
        async with self._http(min(self.timeout_s, 20.0)) as http:
            response = await http.get(f"{self.base_url}/models", headers=self._headers())
        if response.is_error:
            raise _failure(response)
        return True
