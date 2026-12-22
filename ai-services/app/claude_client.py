"""Calls Claude through Anthropic's official SDK and returns the same shape as LlamaClient
({"content", "tool_calls"}), so the assistant works the same with either model.

Credentials, in the SDK's own order: ANTHROPIC_API_KEY (a key from your Claude Console account;
use this on servers), ANTHROPIC_AUTH_TOKEN, or a profile from `ant auth login` (handy on your own
machine). A claude.ai Pro/Max subscription can't be used here: the API is billed to a Claude
Console account."""
import os
from typing import Any

import anthropic

from .errors import ProviderError

REFUSAL_REPLY = "Sorry, I can't help with that request."


def to_claude_tools(tools: list) -> list:
    """OpenAI-style tool definitions (what assistant.py declares) -> Claude tool definitions."""
    return [
        {"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]}
        for t in tools or []
    ]


def _field(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


class ClaudeClient:
    def __init__(
        self,
        model: str | None = None,
        # A chat that routes pages and proposes actions does well at low effort (faster, cheaper);
        # raise it with CLAUDE_EFFORT if answers need more thought
        effort: str | None = None,
        timeout_s: float | None = None,
        # A visitor's own key; when absent the SDK uses this server's credentials
        api_key: str | None = None,
        client: Any = None,
    ):
        self.model = model or os.environ.get("CLAUDE_MODEL") or "claude-opus-5-5"
        self.effort = effort or os.environ.get("CLAUDE_EFFORT") or "low"
        timeout = timeout_s if timeout_s is not None else float(os.environ.get("LLAMA_TIMEOUT_SECONDS") or 60)
        if client is None:
            client = anthropic.AsyncAnthropic(timeout=timeout, **({"api_key": api_key} if api_key else {}))
        self.client = client

    def _provider_error(self, err: Exception) -> Exception:
        if isinstance(err, anthropic.AuthenticationError):
            return ProviderError(401, "Claude rejected the credentials: check ANTHROPIC_API_KEY (or run `ant auth login`)")
        if isinstance(err, anthropic.PermissionDeniedError):
            return ProviderError(403, f"This Claude account can't use {self.model}")
        if isinstance(err, anthropic.NotFoundError):
            return ProviderError(404, f"Model {self.model} wasn't found for this Claude account")
        if isinstance(err, anthropic.RateLimitError):
            return ProviderError(429, "Claude rate limit reached")
        if isinstance(err, anthropic.APIStatusError):
            return ProviderError(err.status_code or 502, f"Claude API error {err.status_code}: {err.message}")
        if isinstance(err, anthropic.APIError):  # connection problems and timeouts
            return ProviderError(502, f"Claude API error: {err.message}")
        return err

    async def chat(self, messages: list, tools: list) -> dict:
        system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
        conversation = [{"role": m["role"], "content": m["content"]} for m in messages if m.get("role") in ("user", "assistant")]
        params: dict = {
            "model": self.model,
            "max_tokens": 16000,
            "messages": conversation,
            "tools": to_claude_tools(tools),
            "tool_choice": {"type": "auto"},
            "output_config": {"effort": self.effort},
            # If a safety check declines, the API retries on a suitable fallback model in the same call
            "betas": ["server-side-fallback-2026-07-01"],
            "fallbacks": "default",
        }
        if system:
            params["system"] = system
        try:
            response = await self.client.beta.messages.create(**params)
        except Exception as err:  # mapped to what callers understand; others pass through
            raise self._provider_error(err) from err

        # The whole fallback chain declined: reply politely, run no tools
        if _field(response, "stop_reason") == "refusal":
            return {"content": REFUSAL_REPLY, "tool_calls": []}

        content = ""
        tool_calls = []
        for block in _field(response, "content") or []:
            kind = _field(block, "type")
            if kind == "text":
                content += _field(block, "text") or ""
            elif kind == "tool_use":
                tool_calls.append({"id": _field(block, "id"), "function": {"name": _field(block, "name"), "arguments": _field(block, "input")}})
        return {"content": content.strip(), "tool_calls": tool_calls}

    async def verify(self) -> bool:
        """Checks the credentials and access to the model without spending tokens."""
        try:
            await self.client.models.retrieve(self.model)
        except Exception as err:
            raise self._provider_error(err) from err
        return True
