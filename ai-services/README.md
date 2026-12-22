# ai-services

The Llama-backed assistant behind BotControl's **AI assistant** panel. It turns a chat into a
reply plus actions for the webapp: open a page, switch vehicle, open the planner, start or stop
a mission, and short suggestions for what to do next.

```
browser ──/api/ai/assist──▶ webapp server ──/v1/assist (Bearer token)──▶ ai-services ──▶ Llama (Ollama / vLLM / llama.cpp)
```

- **Only the webapp server calls this service**, with the shared `AI_SERVICES_TOKEN`. The server
  adds the user's pages and vehicles; every signed-in BotControl user can use it.
- **Actions are proposals.** Every page and vehicle in an action is checked against what the
  webapp sent. The browser runs them through the normal access-checked APIs, and asks the user to
  confirm before starting or stopping a mission. This service never talks to a vehicle.
- Python 3.10+ with **FastAPI** (served by uvicorn). Dependencies are in `requirements.txt`:
  FastAPI, uvicorn, httpx (Llama, Gemini, ChatGPT), the `anthropic` SDK (Claude) and PyMongo
  (API keys in MongoDB). The HTTP API is the same one the earlier Node version served.

## Run locally

```bash
ollama pull llama3.2:3b          # any Llama with tool calling; llama3.1:8b answers better if you have the RAM/GPU
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # once
cp .env.example .env             # then set AI_SERVICES_TOKEN (same value as in server/.env)
                                 # and PORT=8100 (to match AI_SERVICES_URL in server/.env)
.venv/bin/python -m app          # reads .env; variables already set in the shell win
```

Then in `server/.env`:

```
AI_SERVICES_URL=http://127.0.0.1:8100
AI_SERVICES_TOKEN=<the shared token>
```

Settings (environment variables; see `.env.example`): `PORT`, `HOST` (default `0.0.0.0`), `AI_SERVICES_TOKEN`,
`LLAMA_BASE_URL` (default `http://localhost:11434/v1`, Ollama), `LLAMA_MODEL` (default
`llama3.2:3b`), `LLAMA_API_KEY`, `LLAMA_TIMEOUT_SECONDS`.

Docker: `docker build -t penguin-ai-services . && docker run --env-file .env -p 8100:8090 penguin-ai-services`
(inside Docker, point `LLAMA_BASE_URL` at the Ollama host, not `localhost`).

## Choosing the AIs (Llama, Claude, Gemini, ChatGPT)

`AI_PROVIDERS` lists the AIs visitors can pick from, in the order the widget shows them; the
first is the default (BotControl's own panel always uses the default):

```
AI_PROVIDERS=gemini,claude,openai,llama
```

Each one needs its own settings in `.env` (ai-services won't start if one is missing). The keys
stay on this server; customers and visitors never see them.

| id | Shown as | Settings | Where the key comes from |
|---|---|---|---|
| `llama` | Llama | `LLAMA_BASE_URL`, `LLAMA_MODEL` (defaults: local Ollama, `llama3.2:3b`) | none for local Ollama |
| `claude` | Claude | `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` (default `claude-opus-5-5`), `CLAUDE_EFFORT` (default `low`) | Claude Console (platform.claude.com) → API keys. On your own machine `ant auth login` works instead of a key |
| `gemini` | Gemini | `GEMINI_API_KEY`, `GEMINI_MODEL` | Google AI Studio |
| `openai` | ChatGPT | `OPENAI_API_KEY`, `OPENAI_MODEL` | platform.openai.com |

Claude goes through Anthropic's official SDK and is billed to your Claude Console account (a
claude.ai Pro/Max plan can't be used for this). If a safety check declines a request, the API
retries it on a fallback model in the same call; if that also declines, the assistant replies
that it can't help and runs no actions. Gemini and ChatGPT go through their OpenAI-compatible
endpoints; take the model ID from each provider's current model list.

Each request is billed by the AI that answers it, to the account whose key is set here.

### Visitors' own accounts

`VISITOR_KEY_PROVIDERS=gemini,claude,openai` makes those AIs run on **each visitor's own
account** instead of yours. Then:

- This server needs only the model setting for them (`GEMINI_MODEL`, ...), no key, and never uses
  its own key for them.
- When a visitor picks one, the widget shows step-by-step how to get a key from that AI's console
  (Google AI Studio, OpenAI platform, Claude Console), with a link, a key box and **Connect**.
  Connect calls `POST /v1/verify`, which checks the key without spending tokens (it lists or
  looks up models).
- Each chat request carries the visitor's key. It's used for that one call and never stored or
  logged (provider errors that could echo a key are reduced to their status).
- Problems with the visitor's account come back with a `code` the widget understands:
  `provider_key_required`, `provider_key_invalid` (also Gemini's 400 for a bad key),
  `provider_model_unavailable`, `provider_quota`.
- Requests that don't pick an AI (BotControl's own panel) use the first AI that isn't a visitor-key
  one.
- Make sure visitors' accounts can use the models you set: pick widely available ones.
Customer keys' rate limits apply whichever AI is chosen.

### Saved user keys (Connect / Disconnect) and nicknames

With `KEY_ENCRYPTION_SECRET` set, and the calling server naming the signed-in user in the
`X-Penguin-User` header (their login email; the package does this with `getUser`), users type
their own AI key **on Penguin AI's own Connect page**, never on the website:

1. The widget asks the website's server for a link; it calls `POST /v1/connect-sessions`
   `{ provider, origin }` and gets a one-time `url` (15 minutes, for that site, email and AI).
2. The widget opens it in a small window. `GET /connect/<token>` is this server's page: the steps
   for that AI, the key box and an optional nickname. It's on Penguin AI's origin, so the website's
   scripts can't read it, and it has a strict CSP, no referrer and no framing.
3. The page posts to `POST /connect/<token>`: the key is checked with the AI, saved encrypted,
   and the link stops working. Five wrong keys also end the link.
4. The window tells the widget "connected" (AI, nickname, last 4 characters) and closes.

The email comes from the session, not the page, which shows it masked (an***@example.com).
Set `PUBLIC_URL` to the address users' browsers reach this server at. Sessions are kept in memory,
so with several instances, send connect requests to the same one.

Websites can't hand over a key themselves: `POST /v1/credentials` answers `use_connect_page`.
They can still rename and disconnect, which carry no key:

- `PATCH /v1/credentials` `{ provider, nickname }` renames. `DELETE /v1/credentials` `{ provider }`
  (or `{}` for all of theirs) **deletes the record: the key and the email.**
- `GET /v1/providers` then also says, per AI, `connected`, `keyHint` (last 4 characters) and
  `nickname`, plus `storesKeys: true`. `/v1/assist` uses the saved key.
- Records are in the `userKeys` collection of `MONGODB_DB` (or `USER_KEYS_FILE`, default
  `user_keys.json`, when `MONGODB_URI` is empty), one per site, email and AI:

  ```js
  {
    _id: "<customer key id>/gemini/ann@example.com",
    siteId: "341cc9cd",            // the customer API key it came through ("internal" for the token)
    email: "ann@example.com",
    provider: "gemini",
    nickname: "My work Gemini",    // what the widget shows: "My work Gemini is thinking…"
    key: { alg: "AES-256-GCM", nonce: "...", data: "..." },  // encrypted, never in clear
    last4: "7Kq2",
    createdAt, updatedAt, lastUsedAt
  }
  ```
- The key is encrypted with AES-256-GCM using `KEY_ENCRYPTION_SECRET` (never stored in the
  database), and the site, email and AI are bound into it, so a record can't be copied to another
  user. Keep the secret out of git; changing it means users connect again.
- Sites are kept apart: one site can't read or delete another site's users' keys.
- Nicknames are one line, up to 40 characters; empty means the AI's own name.

## API keys for other websites

Customers add the assistant to their own sites with the `@penguinai/ai-assistant` npm package
(`packages/ai-assistant`). Each customer gets their own key, used from their server only:

```bash
.venv/bin/python -m app.keys create "Acme Farms" --nickname acme-prod --rate 30   # prints bsk_... once: send it securely
.venv/bin/python -m app.keys list                           # id, nickname, name, limit, created, last used, state
.venv/bin/python -m app.keys revoke acme-prod               # an id or a nickname
.venv/bin/python -m app.keys rename acme-prod acme-staging  # or: rename <id> --clear
```

A **nickname** is an optional short handle for a key (1-40 letters, digits, spaces, `.`, `-`,
`_`). It's unique among active keys, ignoring case, and can be reused once its key is revoked.
Customers never see it.

### Where keys are stored

Only a SHA-256 hash of each key is stored, never the key itself.

- **MongoDB** (when `MONGODB_URI` is set): the `apiKeys` collection of `MONGODB_DB` (default
  `penguin_ai`). A free MongoDB Atlas cluster is plenty. In Atlas, allow the ai-services machine's
  IP under **Network Access**. Each document:

  ```js
  {
    _id: "ca5fe68f",            // the key id (the part after bsk_)
    name: "Acme Farms",         // who the key is for
    nickname: "acme-prod",      // optional
    nicknameLower: "acme-prod", // only on active keys with a nickname: unique index "active_nickname_unique"
    hash: "9f2c...",            // SHA-256 of the secret
    rateLimitPerMinute: 30,
    createdAt: ISODate(...), revokedAt: null | ISODate(...), lastUsedAt: null | ISODate(...)
  }
  ```

  ai-services keeps the keys in memory and re-reads them every `KEY_CACHE_SECONDS` (default 30),
  so a revoked key stops working within that time. A new key works at once. If MongoDB can't be
  reached, the last list read keeps working; before the first read succeeds, customer requests get
  503 (the webapp's `AI_SERVICES_TOKEN` doesn't need the database). The index is created by the
  first `create`, `rename` or `import`.

  To move existing keys from `keys.json`, run once: `.venv/bin/python -m app.keys import`. They keep working.

- **keys.json** (when `MONGODB_URI` is empty): `keys.json`, or `KEYS_FILE`, which git ignores.
  Back it up with your other secrets. Revoking applies at once.

Each key has its own requests-per-minute limit (default 30); the BotControl
webapp's `AI_SERVICES_TOKEN` has none. Requests with a customer key get a prompt that names the
customer's site instead of BotControl.

For customers to reach it, ai-services must be served over **HTTPS** at a public address (for
example behind the same load balancer as the webapp). Until then only the BotControl webapp can
use it.

## API

`GET /health` → `{ ok, providers }`

`GET /v1/providers` (Bearer token) → `{ "providers": [{ "id": "gemini", "label": "Gemini" }], "default": "gemini" }`

`POST /v1/assist` (Bearer token)

```json
{
  "provider": "gemini",
  "messages": [{ "role": "user", "content": "start north field on mower one" }],
  "context": {
    "routes":   [{ "path": "/fleetmanagement", "description": "Fleet manager" }],
    "vehicles": [{ "id": "VIN123", "name": "Mower One" }],
    "currentPath": "/dashboard",
    "role": "admin"
  }
}
```

→

```json
{
  "reply": "Ready to start \"north field\" on Mower One: confirm it in the app.",
  "actions": [{ "type": "start_mission", "vehicleId": "VIN123", "vehicleName": "Mower One", "mission": "north field" }],
  "suggestions": [],
  "model": "gemini-...",
  "provider": "gemini"
}
```

Action types: `navigate {path}`, `select_vehicle {vehicleId}`, `open_planner {vehicleId?}`,
`start_mission {vehicleId, mission}` (a name hint; the browser matches it to a mission file),
`stop_mission {vehicleId}`.

## Tests

`.venv/bin/python -m pytest` (the models and MongoDB are faked; no Llama or database needed).
If ROS or another tool sets `PYTHONPATH` on your machine, run it as `PYTHONPATH= .venv/bin/python -m pytest`.

## Code

| File | What it does |
|---|---|
| `app/main.py` | FastAPI app: auth, rate limits, `/health`, `/v1/providers`, `/v1/assist`, `/v1/verify` |
| `app/__main__.py` | `python -m app`: reads `.env`, checks settings, runs uvicorn |
| `app/assistant.py` | The tools, system prompt, and checking the model's tool calls into actions |
| `app/providers.py` | `AI_PROVIDERS` / `VISITOR_KEY_PROVIDERS` |
| `app/llama_client.py` | Llama, Gemini and ChatGPT through OpenAI-compatible endpoints |
| `app/claude_client.py` | Claude through the `anthropic` SDK |
| `app/api_keys.py`, `app/keys.py` | Customer API keys (keys.json or MongoDB) and the `keys` command |
