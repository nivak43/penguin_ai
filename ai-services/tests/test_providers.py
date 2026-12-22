import json

import httpx
import pytest

from app import llama_client
from app.assistant import Assistant
from app.errors import ProviderError
from app.llama_client import LlamaClient
from app.main import Providers
from app.providers import load_providers
from tests.conftest import FakeLlama, post_json, run


def test_ai_providers_turns_on_providers_in_order_the_first_is_the_default():
    loaded = load_providers({"AI_PROVIDERS": "gemini, llama", "GEMINI_API_KEY": "g", "GEMINI_MODEL": "gemini-x"})
    assert [(p["id"], p["label"]) for p in loaded.list] == [("gemini", "Gemini"), ("llama", "Llama")]
    assert loaded.default_id == "gemini"
    assert loaded.get("gemini").model == "gemini-x"
    assert loaded.get("openai") is None


def test_missing_provider_settings_stop_startup_with_a_clear_message():
    with pytest.raises(ValueError, match="OPENAI_API_KEY is required"):
        load_providers({"AI_PROVIDERS": "openai"})
    with pytest.raises(ValueError, match="GEMINI_MODEL is required"):
        load_providers({"AI_PROVIDERS": "gemini", "GEMINI_API_KEY": "g"})
    with pytest.raises(ValueError, match='Unknown provider "grok"'):
        load_providers({"AI_PROVIDERS": "grok"})


def test_chatgpt_and_gemini_get_their_own_endpoints_and_keys_without_a_temperature(monkeypatch):
    sent = []

    def handler(request: httpx.Request):
        sent.append({"url": str(request.url), "auth": request.headers.get("authorization"), "body": json.loads(request.content)})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    monkeypatch.setattr(llama_client, "DEFAULT_TRANSPORT", httpx.MockTransport(handler))
    loaded = load_providers({"AI_PROVIDERS": "openai,gemini", "OPENAI_API_KEY": "sk-o", "OPENAI_MODEL": "gpt-x", "GEMINI_API_KEY": "g-k", "GEMINI_MODEL": "gem-x"})
    run(loaded.get("openai").chat(messages=[{"role": "user", "content": "a"}], tools=[]))
    run(loaded.get("gemini").chat(messages=[{"role": "user", "content": "b"}], tools=[]))
    assert sent[0]["url"] == "https://api.openai.com/v1/chat/completions"
    assert sent[0]["auth"] == "Bearer sk-o"
    assert sent[0]["body"]["model"] == "gpt-x"
    assert sent[1]["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert sent[1]["auth"] == "Bearer g-k"
    assert "temperature" not in sent[0]["body"] and "temperature" not in sent[1]["body"]


def test_llama_sends_a_temperature_and_no_key_by_default(monkeypatch):
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    client = LlamaClient(base_url="http://localhost:11434/v1/", model="llama3.2:3b", api_key="", transport=httpx.MockTransport(handler))
    assert run(client.chat(messages=[], tools=[])) == {"content": "hi"}
    assert str(sent[0].url) == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in sent[0].headers
    assert json.loads(sent[0].content)["temperature"] == 0.2


def test_the_server_lists_providers_and_sends_each_message_to_the_chosen_one(client_for):
    assistants = {"llama": Assistant(FakeLlama({"content": "from llama"}, "llama")), "gemini": Assistant(FakeLlama({"content": "from gemini"}, "gemini"))}
    providers = Providers(
        list=[{"id": "llama", "label": "Llama", "model": "l"}, {"id": "gemini", "label": "Gemini", "model": "g"}],
        default_id="llama",
        assistant_for=assistants.get,
    )
    client = client_for(token="t", providers=providers)
    ask = lambda provider: post_json(client, "/v1/assist", {"provider": provider, "messages": [{"role": "user", "content": "hi"}], "context": {}}, "t")
    listed = client.get("/v1/providers", headers={"Authorization": "Bearer t"}).json()
    assert listed == {"providers": [{"id": "llama", "label": "Llama", "needsKey": False}, {"id": "gemini", "label": "Gemini", "needsKey": False}], "default": "llama", "storesKeys": False}

    gemini = ask("gemini").json()
    assert [gemini["reply"], gemini["provider"]] == ["from gemini", "gemini"]
    fallback = ask(None).json()
    assert [fallback["reply"], fallback["provider"]] == ["from llama", "llama"]
    assert ask("grok").status_code == 400


def test_visitor_key_providers_need_only_a_model_and_the_default_skips_them():
    loaded = load_providers({"AI_PROVIDERS": "gemini,llama", "VISITOR_KEY_PROVIDERS": "gemini", "GEMINI_MODEL": "gem-x"})
    assert [(p["id"], p["needsKey"]) for p in loaded.list] == [("gemini", True), ("llama", False)]
    assert loaded.default_id == "llama"
    assert loaded.get("gemini") is None, "no server client for a visitor-key provider"
    assert loaded.client_with_key("gemini", "AIza-visitor").model == "gem-x"
    with pytest.raises(ValueError, match="GEMINI_MODEL is required"):
        load_providers({"AI_PROVIDERS": "gemini", "VISITOR_KEY_PROVIDERS": "gemini"})
    with pytest.raises(ValueError, match="can't use visitor keys"):
        load_providers({"AI_PROVIDERS": "llama", "VISITOR_KEY_PROVIDERS": "llama"})
    with pytest.raises(ValueError, match="isn't in AI_PROVIDERS"):
        load_providers({"AI_PROVIDERS": "llama", "VISITOR_KEY_PROVIDERS": "openai"})


def test_a_visitors_key_is_used_for_their_request_only_and_key_problems_are_explained(client_for, capsys):
    valid = "AIza-valid-visitor-key-123"
    used = []

    class VisitorClient:
        model = "gem-x"

        def __init__(self, key):
            self.key = key

        async def chat(self, messages, tools):
            used.append(self.key)
            if self.key == valid:
                return {"content": "Hi from your Gemini"}
            if self.key.startswith("quota"):
                raise ProviderError(429, "x")
            raise ProviderError(401, "x")

        async def verify(self):
            if self.key != valid:
                raise ProviderError(401, "x")
            return True

    async def verify_key(_id, key):
        return await VisitorClient(key).verify()

    llama = Assistant(FakeLlama({"content": "llama"}, "l"))
    providers = Providers(
        list=[{"id": "gemini", "label": "Gemini", "model": "gem-x", "needsKey": True}, {"id": "llama", "label": "Llama", "model": "l", "needsKey": False}],
        default_id="llama",
        assistant_for=lambda i: llama if i == "llama" else None,
        needs_key=lambda i: i == "gemini",
        assistant_with_key=lambda _i, key: Assistant(VisitorClient(key)),
        verify_key=verify_key,
    )
    client = client_for(token="t", providers=providers)
    post = lambda path, body: post_json(client, path, body, "t")
    chat = lambda key: post("/v1/assist", {"provider": "gemini", "credentials": key and {"apiKey": key}, "messages": [{"role": "user", "content": "hi"}], "context": {}})

    res = chat(None)
    assert (res.status_code, res.json()["code"]) == (400, "provider_key_required")

    res = chat("wrong-key-123456")
    assert (res.status_code, res.json()["code"]) == (400, "provider_key_invalid")
    assert "Gemini didn't accept this API key" in res.json()["error"]

    res = chat("quota-key-123456")
    assert (res.status_code, res.json()["code"]) == (429, "provider_quota")

    assert chat("has spaces in it").json()["code"] == "provider_key_invalid"

    body = chat(valid).json()
    assert [body["reply"], body["provider"]] == ["Hi from your Gemini", "gemini"]
    assert used == ["wrong-key-123456", "quota-key-123456", valid]

    res = post("/v1/verify", {"provider": "gemini", "credentials": {"apiKey": valid}})
    assert (res.status_code, res.json()) == (200, {"ok": True})
    assert post("/v1/verify", {"provider": "gemini", "credentials": {"apiKey": "wrong-key-123456"}}).json()["code"] == "provider_key_invalid"

    assert post("/v1/assist", {"messages": [{"role": "user", "content": "hi"}], "context": {}}).json()["reply"] == "llama", "requests without a provider use the shared default"

    logged = capsys.readouterr()
    assert valid not in logged.err + logged.out and "wrong-key" not in logged.err + logged.out, "keys never reach the logs"


def test_geminis_400_for_a_bad_key_counts_as_a_key_error():
    transport = httpx.MockTransport(lambda _r: httpx.Response(400, json={"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}))
    client = LlamaClient(base_url="https://example.test/v1", model="m", api_key="bad-key-123456", transport=transport)
    with pytest.raises(ProviderError) as caught:
        run(client.verify())
    assert caught.value.provider_status == 401 and "bad-key" not in str(caught.value)
    with pytest.raises(ProviderError) as caught:
        run(client.chat(messages=[], tools=[]))
    assert caught.value.provider_status == 401
