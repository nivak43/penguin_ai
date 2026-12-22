"""The BotControl assistant: turns a chat into a reply plus a list of actions for the webapp to
carry out (navigate, pick a vehicle, open the planner, start or stop a mission) and short
suggestions. Actions are checked here against the routes and vehicles the webapp sent, and the
webapp runs them through its own access-checked APIs, asking the user before anything that moves
a vehicle. This service never talks to a vehicle itself."""
import json
from typing import Any

from .errors import RequestError

MAX_HISTORY = 12
MAX_MESSAGE_CHARS = 4000
MAX_SUGGESTIONS = 5


def _tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    parameters: dict = {"type": "object", "properties": properties}
    if required:
        parameters["required"] = required
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


_VEHICLE = {"type": "string", "description": "Vehicle id or name from the list"}

TOOLS = [
    _tool("navigate", "Open a page of the BotControl webapp.",
          {"path": {"type": "string", "description": "One of the page paths listed in the system prompt"}}, ["path"]),
    _tool("select_vehicle", "Make a vehicle the active one in the webapp.", {"vehicle": _VEHICLE}, ["vehicle"]),
    _tool("open_planner", "Open the route planner, optionally for a given vehicle, so the user can plan a path or mission.",
          {"vehicle": {"type": "string", "description": "Vehicle id or name from the list (optional)"}}),
    _tool("start_mission", "Propose starting a saved mission on a vehicle. The user always confirms before it starts.",
          {"vehicle": _VEHICLE, "mission": {"type": "string", "description": "Mission file name, or words from it, as the user said"}},
          ["vehicle", "mission"]),
    _tool("stop_mission", "Propose stopping the running mission on a vehicle. The user always confirms first.",
          {"vehicle": _VEHICLE}, ["vehicle"]),
    _tool("suggest", "Offer the user a few short next steps or things they can do in BotControl.",
          {"items": {"type": "array", "items": {"type": "string"}, "description": f"At most {MAX_SUGGESTIONS}"}}, ["items"]),
]


def js_str(value: Any) -> str:
    """String(value ?? "") as the Node service did: None -> "", True -> "true", 2.0 -> "2"."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, dict):
        return "[object Object]"
    if isinstance(value, list):
        return ",".join(js_str(v) for v in value)
    return str(value)


def clip(value: Any, limit: int) -> str:
    return js_str(value)[:limit]


def build_system_prompt(*, routes: list, vehicles: list, currentPath: str, role: str, site: dict | None, **_: Any) -> str:
    route_lines = "\n".join(f"- {r['path']}: {r['description']}" for r in routes)
    vehicle_lines = "\n".join(f'- id {v["id"]}, name "{v["name"]}"' for v in vehicles) if vehicles else "- (no vehicles assigned)"
    if site:
        intro = [
            f"You are the assistant on {site['name']}'s website, which works with Penguin AI's autonomous vehicles and mowers.",
            "Help the user get around the site, manage missions and decide what to do next. Be brief.",
        ]
    else:
        intro = [
            "You are the Penguin assistant inside Penguin AI's web app for autonomous vehicles and mowers.",
            "Help the user get around the app, manage missions and decide what to do next. Be brief.",
        ]
    return "\n".join([
        *intro,
        "Use the tools to act: navigate to pages, select a vehicle, open the planner, start or stop missions,",
        "and suggest next steps. Only use page paths and vehicles from the lists below; if the user asks",
        "for something not listed, say so instead of guessing. Starting or stopping a mission is only",
        "proposed: the user confirms it in the app. Never claim a vehicle has moved.",
        "",
        f"The user's role: {role or 'unknown'}. They are on page: {currentPath or 'unknown'}.",
        "",
        "Pages:",
        route_lines,
        "",
        "Vehicles the user can access:",
        vehicle_lines,
    ])


def parse_arguments(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        return {}
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def repair_brackets(text: str) -> str:
    """Closes brackets a small model forgot ({"items":["a","b"}} -> {"items":["a","b"]}})."""
    pairs = {"{": "}", "[": "]"}
    stack: list[str] = []
    out: list[str] = []
    in_string = False
    i = 0
    while i < len(text):
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\":
                out.append(text[i + 1] if i + 1 < len(text) else "")
                i += 1
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in "}]":
            while stack and stack[-1] != ch:
                out.append(stack.pop())
            if stack:
                stack.pop()
        out.append(ch)
        i += 1
    return "".join(out) + "".join(reversed(stack))


def parse_loose_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return json.loads(repair_brackets(text))


def tool_calls_from_content(content: Any) -> list:
    """Small Llama models sometimes write the tool call as JSON text instead of a tool call."""
    text = js_str(content).strip()
    if not text.startswith("{"):
        return []
    try:
        parsed = parse_loose_json(text)
    except ValueError:
        return []
    if not isinstance(parsed, dict):
        return []
    fn = parsed.get("function") if isinstance(parsed.get("function"), dict) else {}
    name = parsed.get("name") or fn.get("name")
    args = parsed.get("parameters") or parsed.get("arguments") or fn.get("arguments")
    return [{"function": {"name": name, "arguments": args}}] if name else []


def find_vehicle(vehicles: list, ref: Any) -> dict | None:
    wanted = clip(ref, 200).strip().lower()
    if not wanted:
        return None
    for test in (
        lambda v: v["id"].lower() == wanted,
        lambda v: v["name"].lower() == wanted,
        lambda v: wanted in v["name"].lower() or v["name"].lower() in wanted,
    ):
        for vehicle in vehicles:
            if test(vehicle):
                return vehicle
    return None


def to_actions(tool_calls: list, *, routes: list, vehicles: list, **_: Any) -> tuple[list, list, list]:
    """The model's tool calls as checked actions; anything invalid is dropped with a note."""
    route_paths = {r["path"] for r in routes}
    actions: list = []
    suggestions: list = []
    notes: list = []

    for call in tool_calls:
        fn = call.get("function") if isinstance(call, dict) and isinstance(call.get("function"), dict) else {}
        name = fn.get("name")
        args = parse_arguments(fn.get("arguments"))

        def need_vehicle():
            vehicle = find_vehicle(vehicles, args.get("vehicle"))
            if not vehicle:
                notes.append(f'I couldn\'t find a vehicle called "{clip(args.get("vehicle"), 80)}" among yours.')
            return vehicle

        if name == "navigate":
            path = clip(args.get("path"), 200).strip()
            if path in route_paths:
                actions.append({"type": "navigate", "path": path})
            else:
                notes.append(f'There\'s no page "{clip(path, 80)}" I can open.')
        elif name == "select_vehicle":
            vehicle = need_vehicle()
            if vehicle:
                actions.append({"type": "select_vehicle", "vehicleId": vehicle["id"], "vehicleName": vehicle["name"]})
        elif name == "open_planner":
            if args.get("vehicle"):
                vehicle = need_vehicle()
                if vehicle:
                    actions.append({"type": "open_planner", "vehicleId": vehicle["id"], "vehicleName": vehicle["name"]})
            else:
                actions.append({"type": "open_planner"})
        elif name == "start_mission":
            vehicle = need_vehicle()
            mission = clip(args.get("mission"), 200).strip()
            if vehicle and mission:
                actions.append({"type": "start_mission", "vehicleId": vehicle["id"], "vehicleName": vehicle["name"], "mission": mission})
            elif vehicle:
                notes.append("Which mission should I start?")
        elif name == "stop_mission":
            vehicle = need_vehicle()
            if vehicle:
                actions.append({"type": "stop_mission", "vehicleId": vehicle["id"], "vehicleName": vehicle["name"]})
        elif name == "suggest":
            items = args.get("items") if isinstance(args.get("items"), list) else []
            for item in items:
                text = clip(item, 200).strip()
                if text and len(suggestions) < MAX_SUGGESTIONS:
                    suggestions.append(text)
    return actions, suggestions, notes


def describe_action(action: dict) -> str:
    kind = action["type"]
    if kind == "navigate":
        return f"Opening {action['path']}."
    if kind == "select_vehicle":
        return f"Switching to {action['vehicleName']}."
    if kind == "open_planner":
        return f"Opening the planner for {action['vehicleName']}." if action.get("vehicleName") else "Opening the planner."
    if kind == "start_mission":
        return f'Ready to start "{action["mission"]}" on {action["vehicleName"]}: confirm it in the app.'
    if kind == "stop_mission":
        return f"Ready to stop the mission on {action['vehicleName']}: confirm it in the app."
    return ""


def _is_id(value: Any) -> bool:
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


def normalize_input(body: Any) -> dict:
    """Validates the request body the webapp sends; returns the cleaned input or raises."""
    body = body if isinstance(body, dict) else {}
    history = body.get("messages") if isinstance(body.get("messages"), list) else []
    messages = [
        {"role": m["role"], "content": clip(m["content"], MAX_MESSAGE_CHARS)}
        for m in history
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"].strip()
    ][-MAX_HISTORY:]
    if not messages or messages[-1]["role"] != "user":
        raise RequestError(400, "The last message must be from the user")
    context = body.get("context") if isinstance(body.get("context"), dict) else {}
    raw_routes = context.get("routes") if isinstance(context.get("routes"), list) else []
    routes = [
        {"path": clip(r["path"], 200), "description": clip(r.get("description"), 200)}
        for r in raw_routes
        if isinstance(r, dict) and isinstance(r.get("path"), str) and r["path"].startswith("/")
    ][:100]
    raw_vehicles = context.get("vehicles") if isinstance(context.get("vehicles"), list) else []
    vehicles = [
        {"id": clip(v["id"], 100), "name": clip(v.get("name") or v["id"], 100)}
        for v in raw_vehicles
        if isinstance(v, dict) and _is_id(v.get("id"))
    ][:200]
    return {
        "messages": messages,
        "routes": routes,
        "vehicles": vehicles,
        "currentPath": clip(context.get("currentPath"), 200),
        "role": clip(context.get("role"), 50),
    }


class Assistant:
    def __init__(self, llama: Any):
        self.llama = llama

    async def assist(self, body: Any, site: dict | None = None) -> dict:
        """site: {"name"} when a customer's website (API key) is asking, not BotControl."""
        data = {**normalize_input(body), "site": {"name": clip(site["name"], 100)} if site else None}
        message = await self.llama.chat(messages=[{"role": "system", "content": build_system_prompt(**data)}, *data["messages"]], tools=TOOLS)

        tool_calls = message.get("tool_calls") if isinstance(message.get("tool_calls"), list) else []
        content = js_str(message.get("content") or "").strip()
        if not tool_calls:
            from_text = tool_calls_from_content(content)
            if from_text:
                tool_calls = from_text
                content = ""

        actions, suggestions, notes = to_actions(tool_calls, **data)
        reply = (
            "\n\n".join(p for p in [content, *notes] if p)
            or " ".join(d for d in map(describe_action, actions) if d)
            or ("Here are a few things you can do:" if suggestions else "Sorry, I didn't catch that. Could you rephrase?")
        )
        return {"reply": reply, "actions": actions, "suggestions": suggestions, "model": self.llama.model}
