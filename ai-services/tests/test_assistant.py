import json

import pytest

from app.assistant import Assistant
from app.errors import RequestError
from tests.conftest import FakeLlama, post_json, run

CONTEXT = {
    "routes": [
        {"path": "/fleetmanagement", "description": "Fleet manager"},
        {"path": "/planner", "description": "Route planner"},
    ],
    "vehicles": [
        {"id": "VIN123", "name": "Mower One"},
        {"id": "VIN456", "name": "Patrol Bot"},
    ],
    "currentPath": "/dashboard",
    "role": "admin",
}


def ask(llama, text="hi"):
    return run(Assistant(llama).assist({"messages": [{"role": "user", "content": text}], "context": CONTEXT}))


def test_tool_calls_become_checked_actions():
    llama = FakeLlama({
        "content": "",
        "tool_calls": [
            {"function": {"name": "navigate", "arguments": json.dumps({"path": "/fleetmanagement"})}},
            {"function": {"name": "start_mission", "arguments": {"vehicle": "mower one", "mission": "north field"}}},
            {"function": {"name": "suggest", "arguments": {"items": ["Check battery", "Plan a route"]}}},
        ],
    })
    result = ask(llama, "start north field on mower one")
    assert result["actions"] == [
        {"type": "navigate", "path": "/fleetmanagement"},
        {"type": "start_mission", "vehicleId": "VIN123", "vehicleName": "Mower One", "mission": "north field"},
    ]
    assert result["suggestions"] == ["Check battery", "Plan a route"]
    assert "Opening /fleetmanagement" in result["reply"]
    assert "VIN123" in llama.calls[0]["messages"][0]["content"]


def test_unknown_pages_and_vehicles_are_dropped_with_a_note():
    llama = FakeLlama({
        "content": "",
        "tool_calls": [
            {"function": {"name": "navigate", "arguments": {"path": "/admin/secret"}}},
            {"function": {"name": "stop_mission", "arguments": {"vehicle": "someone else's bot"}}},
        ],
    })
    result = ask(llama)
    assert result["actions"] == []
    assert "no page" in result["reply"]
    assert "couldn't find a vehicle" in result["reply"]


def test_a_tool_call_written_as_json_text_is_understood():
    result = ask(FakeLlama({"content": '{"name": "open_planner", "parameters": {"vehicle": "VIN456"}}'}))
    assert result["actions"] == [{"type": "open_planner", "vehicleId": "VIN456", "vehicleName": "Patrol Bot"}]


def test_json_text_with_a_missing_bracket_is_repaired():
    result = ask(FakeLlama({"content": '{"name":"suggest","parameters":{"items":["Plan a route","View the planner"}}'}))
    assert result["suggestions"] == ["Plan a route", "View the planner"]


def test_the_last_message_must_be_from_the_user():
    assistant = Assistant(FakeLlama({"content": "x"}))
    with pytest.raises(RequestError, match="last message"):
        run(assistant.assist({"messages": [{"role": "assistant", "content": "hello"}], "context": CONTEXT}))


def test_the_http_server_requires_the_shared_token(client_for):
    llama = FakeLlama({"content": "Hello!"})
    client = client_for(token="secret", assistant=Assistant(llama), model=llama.model)
    body = {"messages": [{"role": "user", "content": "hi"}], "context": CONTEXT}
    assert post_json(client, "/v1/assist", body, "nope").status_code == 401
    ok = post_json(client, "/v1/assist", body, "secret")
    assert ok.status_code == 200
    assert ok.json()["reply"] == "Hello!"
    assert ok.headers["cache-control"] == "no-store"


def test_unknown_routes_answer_404_after_auth_and_bad_bodies_400(client_for):
    client = client_for(token="secret", assistant=Assistant(FakeLlama({"content": "x"})), model="m")
    assert client.get("/v1/nothing").status_code == 401
    missing = client.get("/v1/nothing", headers={"Authorization": "Bearer secret"})
    assert (missing.status_code, missing.json()) == (404, {"error": "Not found"})
    bad = client.post("/v1/assist", content="{not json", headers={"Authorization": "Bearer secret"})
    assert (bad.status_code, bad.json()) == (400, {"error": "Body must be JSON"})
    big = client.post("/v1/assist", content="x" * (256 * 1024 + 1), headers={"Authorization": "Bearer secret"})
    assert big.status_code == 413
    assert client.get("/health").json() == {"ok": True, "providers": ["default"]}
