from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from app.assistant import TOOLS, Assistant
from app.claude_client import ClaudeClient
from tests.conftest import run

CONTEXT = {"routes": [{"path": "/planner", "description": "Route planner"}], "vehicles": [{"id": "VIN1", "name": "Mower One"}]}


class FakeSdk:
    def __init__(self, respond):
        self.calls = []

        async def create(**params):
            self.calls.append(params)
            return respond(params)

        self.beta = NS(messages=NS(create=create))


def test_claude_tool_calls_become_assistant_actions():
    sdk = FakeSdk(lambda _p: NS(stop_reason="tool_use", content=[
        NS(type="thinking", thinking=""),
        NS(type="text", text="Opening the planner."),
        NS(type="tool_use", id="t1", name="open_planner", input={"vehicle": "Mower One"}),
    ]))
    claude = ClaudeClient(client=sdk, model="claude-opus-5-5", effort="low")
    result = run(Assistant(claude).assist({"messages": [{"role": "user", "content": "plan for mower one"}], "context": CONTEXT}))

    assert result["actions"] == [{"type": "open_planner", "vehicleId": "VIN1", "vehicleName": "Mower One"}]
    assert result["reply"] == "Opening the planner."

    sent = sdk.calls[0]
    assert sent["model"] == "claude-opus-5-5"
    assert "Penguin assistant" in sent["system"]
    assert sent["messages"] == [{"role": "user", "content": "plan for mower one"}]
    assert len(sent["tools"]) == len(TOOLS)
    assert sorted(sent["tools"][0]) == ["description", "input_schema", "name"]
    assert sent["output_config"] == {"effort": "low"}
    assert sent["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in sent["betas"]
    assert "temperature" not in sent, "sampling parameters are rejected by current models"


def test_a_refusal_runs_no_tools():
    sdk = FakeSdk(lambda _p: NS(stop_reason="refusal", content=[NS(type="tool_use", id="t1", name="stop_mission", input={"vehicle": "Mower One"})]))
    result = run(Assistant(ClaudeClient(client=sdk)).assist({"messages": [{"role": "user", "content": "x"}], "context": CONTEXT}))
    assert result["actions"] == []
    assert "can't help" in result["reply"]


def test_bad_credentials_give_a_clear_error():
    def respond(_p):
        response = httpx.Response(401, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        raise anthropic.AuthenticationError("invalid x-api-key", response=response, body=None)

    claude = ClaudeClient(client=FakeSdk(respond))
    with pytest.raises(Exception, match="ANTHROPIC_API_KEY") as caught:
        run(claude.chat(messages=[{"role": "user", "content": "hi"}], tools=[]))
    assert caught.value.provider_status == 401
