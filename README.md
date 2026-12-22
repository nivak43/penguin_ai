# Penguin AI

An AI assistant that any website can add: a chat button with the Penguin AI logo where users pick
an AI (Llama, Gemini, Claude or ChatGPT), chat with it, and let it act on the site (open pages,
switch vehicles, start missions after confirming).

| Folder | What it is |
|---|---|
| [`ai-services/`](ai-services/README.md) | The backend (Python, FastAPI). Talks to the AIs, checks each website's API key (`bsk_...`), rate-limits it, stores keys in MongoDB, and hosts the page where users connect their own AI account. |
| [`packages/ai-assistant/`](packages/ai-assistant/README.md) | The npm package `@penguinai/ai-assistant` that a website installs: a server route that holds the site's key, and the chat widget. |

```
user's browser ─▶ widget ─▶ website's server (package, holds the bsk_ key) ─▶ ai-services ─▶ Llama / Gemini / Claude / ChatGPT
                    │                                                           │
                    └─ "Connect on Penguin AI" window ─ user's own AI key ──────┴─▶ MongoDB (encrypted)
```

## 1. Get the code

```bash
git clone https://github.com/nivak43/penguin_ai.git
cd penguin_ai
```

You need:

- **Python 3.10+** for ai-services
- **Node.js 18+** for the npm package and the demo site
- **Ollama** with a Llama model, for the free built-in AI: `ollama pull llama3.2:3b`
- **MongoDB** (optional, recommended): a free [MongoDB Atlas](https://www.mongodb.com/atlas)
  cluster. Without it, keys are kept in local JSON files.

## 2. Install

```bash
npm run setup          # creates ai-services/.venv and installs the Python packages
```

## 3. Configure

```bash
cp ai-services/.env.example ai-services/.env
```

Then edit `ai-services/.env`. The settings that matter most:

| Setting | What to put |
|---|---|
| `PORT` | `8100` |
| `AI_SERVICES_TOKEN` | A long random secret for internal callers: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `AI_PROVIDERS` | Which AIs to offer (the first is the default), e.g. `llama,gemini,claude,openai` |
| `VISITOR_KEY_PROVIDERS` | AIs that run on each user's own account (they connect their own key), e.g. `gemini,claude,openai` |
| `MONGODB_URI` | Your Atlas connection string, `mongodb+srv://<user>:<password>@<cluster>/` (empty: local files) |
| `MONGODB_DB` | `penguin_ai` |
| `KEY_ENCRYPTION_SECRET` | Another long random secret. It encrypts the AI keys users connect; keep it safe, because changing it means users connect again. |
| `PUBLIC_URL` | Where users' browsers reach ai-services (for the Connect page), e.g. `https://ai.example.com`. Empty is fine locally. |

`.env.example` lists every setting with an explanation. **Never commit `.env`**: it's git-ignored,
as are `keys.json` and `user_keys.json`.

MongoDB tips: a password with `@`, `:` or `/` is handled for you. If Atlas says "bad auth", reset
the database user's password under **Database Access** (it isn't your Atlas login password), and
allow your IP address under **Network Access**.

## 4. Run

```bash
npm start              # ai-services on http://127.0.0.1:8100
```

It prints which AIs are on and where keys are stored. Check it with
`curl http://127.0.0.1:8100/health`.

## 5. Give a website access (API keys)

Each website that uses Penguin AI gets its own key:

```bash
npm run keys:create "BotControl"        # prints a bsk_... key ONCE: copy it now
npm run keys:list                       # names, limits, last used, revoked
npm run keys:revoke <key id>            # turn a key off
npm run keys -- rename <key id> <nickname>
npm run keys -- import                  # copy keys.json into MongoDB (once, when you switch)
```

Only a hash of each key is stored, so a lost key can't be shown again; create a new one. Manage
keys with these commands rather than editing MongoDB by hand.

## 6. Try it: the demo site

```bash
# put the key from step 5 in packages/ai-assistant/example/.env:
#   PENGUIN_AI_API_KEY=bsk_...
#   PENGUIN_AI_URL=http://127.0.0.1:8100
npm run demo           # http://localhost:5055
```

Open it, click the Penguin button, choose an AI and chat.

## 7. Add it to your website

On your server (Express shown; Next.js and others are in the
[package README](packages/ai-assistant/README.md)):

```js
const { createAssistantHandler } = require("@penguinai/ai-assistant");

app.all("/api/assistant", requireLogin, express.json(), createAssistantHandler({
  // PENGUIN_AI_API_KEY and PENGUIN_AI_URL come from your server's environment
  routes: [{ path: "/orders", description: "Your orders" }],   // pages the assistant may open
  getUser: (req) => req.user.email,                             // the signed-in user (see below)
}));
```

In the browser:

```js
import { mountAssistant } from "@penguinai/ai-assistant/widget";
mountAssistant({ endpoint: "/api/assistant", onAction: (action) => { /* ... */ } });
```

Until the package is published on npm, install it from this folder:
`"@penguinai/ai-assistant": "file:../penguin_ai/packages/ai-assistant"`.

### Users' own AI accounts

For Gemini, Claude and ChatGPT, users connect **their own** account. They click **Connect on
Penguin AI** in the widget, and a Penguin AI window opens where they type their API key and an
optional nickname ("My work Gemini"). The key goes straight to Penguin AI, never through your
website, and is saved encrypted in MongoDB under their login email (from `getUser`).
**Disconnect** deletes the key and the email. Details:
[ai-services/README.md](ai-services/README.md#saved-user-keys-connect--disconnect-and-nicknames).

## Look at the data

In Atlas, open your cluster, then **Browse Collections**, then the `penguin_ai` database:

- `apiKeys`: websites' keys (hashes only)
- `userKeys`: users' connected AIs (email, AI, nickname, last 4 characters, encrypted key)

Or from a terminal: `mongosh "$(grep '^MONGODB_URI=' ai-services/.env | cut -d= -f2-)"`, then
`use penguin_ai` and `db.userKeys.find({}, { email: 1, provider: 1, nickname: 1 })`.

## Tests

```bash
npm test               # pytest for ai-services, node --test for the package
```

## Docker

```bash
docker build -t penguin-ai-services ai-services
docker run --env-file ai-services/.env -p 8100:8100 penguin-ai-services
```

## BotControl

The BotControl webapp (boson_webapp5) uses the package like any website. Its `server/` mounts the
route at `/api/ai/assistant` behind its login, with its own key (`PENGUIN_AI_API_KEY` and
`PENGUIN_AI_URL` in `server/.env`) and `getUser` from the login token. Its `frontend/` mounts the
widget and carries out the actions (pages, vehicles, planner, and missions through BotControl's
confirm dialog). It links the package as `file:../../penguin_ai/packages/ai-assistant`, so clone
this repo next to boson_webapp5.

## Troubleshooting

| You see | Do this |
|---|---|
| "The assistant isn't set up correctly." | The website's `PENGUIN_AI_API_KEY` was rejected. Run `npm run keys:list`: is the key there and active? |
| "can't check API keys right now" | ai-services can't reach MongoDB. Check `MONGODB_URI`, Atlas Network Access and the password. |
| "Port 8100 is already in use" | Another ai-services is running: stop it first. |
| The Connect window doesn't open | Allow pop-ups for your website. |
