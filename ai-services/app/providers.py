"""The models the assistant can use. AI_PROVIDERS lists the ones to turn on, in the order the
widget shows them, e.g. AI_PROVIDERS=llama,claude,gemini,openai.

VISITOR_KEY_PROVIDERS lists those that run on each visitor's own account: the widget walks the
visitor through getting a key, and every request carries it. For those, this server needs the
model but no key, and never uses its own key. The others use this server's settings, which must
be present or ai-services refuses to start. The default (for requests that don't pick an AI, such
as BotControl's own panel) is the first provider that doesn't need a visitor key."""
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .claude_client import ClaudeClient
from .llama_client import LlamaClient


def _required(env: Mapping[str, str], name: str, provider: str) -> str:
    if not env.get(name):
        raise ValueError(f"{name} is required when AI_PROVIDERS includes {provider}")
    return env[name]


def _timeout(env: Mapping[str, str]) -> float:
    return float(env.get("LLAMA_TIMEOUT_SECONDS") or 60)


@dataclass
class Factory:
    label: str
    create: Callable[[Mapping[str, str], str | None], Any]
    visitor_keys: bool = True


PROVIDERS: dict[str, Factory] = {
    "llama": Factory(
        label="Llama",
        visitor_keys=False,  # runs on your own Ollama/vLLM server
        create=lambda env, _key: LlamaClient(
            base_url=env.get("LLAMA_BASE_URL") or "http://localhost:11434/v1",
            model=env.get("LLAMA_MODEL") or "llama3.2:3b",
            api_key=env.get("LLAMA_API_KEY") or "",
            timeout_s=_timeout(env),
        ),
    ),
    # Credentials: ANTHROPIC_API_KEY, or an `ant auth login` profile on this machine
    "claude": Factory(
        label="Claude",
        create=lambda env, key: ClaudeClient(
            model=env.get("CLAUDE_MODEL") or "claude-opus-5-5",
            effort=env.get("CLAUDE_EFFORT") or "low",
            timeout_s=_timeout(env),
            api_key=key or None,
        ),
    ),
    "gemini": Factory(
        label="Gemini",
        create=lambda env, key: LlamaClient(
            base_url=env.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai",
            api_key=key or _required(env, "GEMINI_API_KEY", "gemini"),
            model=_required(env, "GEMINI_MODEL", "gemini"),
            timeout_s=_timeout(env),
            temperature=None,
        ),
    ),
    "openai": Factory(
        label="ChatGPT",
        create=lambda env, key: LlamaClient(
            base_url=env.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
            api_key=key or _required(env, "OPENAI_API_KEY", "openai"),
            model=_required(env, "OPENAI_MODEL", "openai"),
            timeout_s=_timeout(env),
            temperature=None,
        ),
    ),
}

# Placeholder that only makes the factory check the model setting; never used for requests
CHECK_KEY = "visitor-key-check"


def parse_ids(value: str | None) -> list[str]:
    ids: list[str] = []
    for part in str(value or "").split(","):
        part = part.strip().lower()
        if part and part not in ids:
            ids.append(part)
    return ids


class LoadedProviders:
    """list: [{id, label, model, needsKey}], default_id; get(id) -> this server's client (None for
    visitor-key providers); needs_key(id); client_with_key(id, key) -> a client for one request
    on the visitor's account."""

    def __init__(self, env: Mapping[str, str], factories: dict[str, Factory], ids: list[str], entries: dict):
        self._env = env
        self._factories = factories
        self._entries = entries
        shared = [i for i in ids if not entries[i]["needsKey"]]
        self.default_id = shared[0] if shared else ids[0]
        self.list = [{"id": i, "label": entries[i]["label"], "model": entries[i]["model"], "needsKey": entries[i]["needsKey"]} for i in ids]

    def get(self, provider_id: str):
        entry = self._entries.get(provider_id)
        return entry["client"] if entry else None

    def needs_key(self, provider_id: str) -> bool:
        entry = self._entries.get(provider_id)
        return bool(entry and entry["needsKey"])

    def client_with_key(self, provider_id: str, key: str):
        return self._factories[provider_id].create(self._env, key) if self.needs_key(provider_id) else None


def load_providers(env: Mapping[str, str], factories: dict[str, Factory] = PROVIDERS) -> LoadedProviders:
    ids = parse_ids(env.get("AI_PROVIDERS") or env.get("LLM_PROVIDER") or "llama")
    if not ids:
        raise ValueError("AI_PROVIDERS is empty")
    visitor_ids = parse_ids(env.get("VISITOR_KEY_PROVIDERS"))
    for provider_id in visitor_ids:
        if provider_id not in ids:
            raise ValueError(f'VISITOR_KEY_PROVIDERS has "{provider_id}", which isn\'t in AI_PROVIDERS')
    entries = {}
    for provider_id in ids:
        factory = factories.get(provider_id)
        if not factory:
            raise ValueError(f'Unknown provider "{provider_id}" in AI_PROVIDERS: use {", ".join(factories)}')
        needs_key = provider_id in visitor_ids
        if needs_key and not factory.visitor_keys:
            raise ValueError(f"{provider_id} can't use visitor keys: remove it from VISITOR_KEY_PROVIDERS")
        # For visitor-key providers, build once with a placeholder key to check the other settings
        client = factory.create(env, CHECK_KEY if needs_key else None)
        entries[provider_id] = {"label": factory.label, "needsKey": needs_key, "client": None if needs_key else client, "model": client.model}
    return LoadedProviders(env, factories, ids, entries)
