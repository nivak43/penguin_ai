# @penguinai/ai-assistant

Add the Penguin AI assistant to your website. A button with the Penguin AI logo opens a chat panel;
the visitor picks which AI to talk to (Gemini, Claude, ChatGPT or Llama, whichever Penguin AI has
turned on for you), and every message goes to that AI. It can also open your pages, suggest next
steps, and start or stop missions on Penguin AI vehicles (always after the visitor confirms).

```
visitor picks "Gemini" ─▶ widget ─▶ your server route ─▶ Penguin AI ai-services ─▶ Gemini
                          (logo,     (holds your key)      (holds the AI keys)
                           picker)
```

You never need your own Gemini, OpenAI or Anthropic key: either Penguin AI connects to the AI, or
(for AIs Penguin AI sets up that way) each visitor connects their own account, guided step by step in
the widget. Your Penguin AI key decides which AIs you get and how many requests per minute.

It comes in two halves:

| Part | Runs on | Does |
|---|---|---|
| `@penguinai/ai-assistant` | **your server** | Holds your API key and calls Penguin AI |
| `@penguinai/ai-assistant/widget` | the browser | Chat button and panel; calls **your** server route |

> **Never put your API key in browser code.** Anyone can read it there and use it on your
> account. The widget never needs it.

## 1. Get an API key

Ask Penguin AI for a key. It looks like `bsk_1a2b3c4d_…`. Keep it in your server's
environment:

```bash
PENGUIN_AI_API_KEY=bsk_...
PENGUIN_AI_URL=https://<the ai-services address Penguin AI gives you>
```

## 2. Install

```bash
npm install @penguinai/ai-assistant
```

Node 18 or newer. No other dependencies.

## 3. Add a route on your server

List the pages the assistant may open. Put your own login check in front of the route, so only
your users can use (and spend) your key.

The route answers **GET** (which AIs the widget should offer) and **POST** (the chat), so mount
it for both.

**Express**

```js
const express = require("express");
const { createAssistantHandler } = require("@penguinai/ai-assistant");

const app = express();
app.all(
  "/api/assistant",
  requireLogin,                       // your own auth middleware
  express.json(),
  createAssistantHandler({
    routes: [
      { path: "/orders", description: "Your orders and their status" },
      { path: "/fleet", description: "Your mowers and vehicles" },
    ],
    // Optional, per signed-in user: which vehicles they may act on
    getContext: async (req) => ({
      vehicles: await db.vehiclesFor(req.user.id), // [{ id, name }]
      role: req.user.role,
    }),
  })
);
```

**Next.js (App Router)**: `app/api/assistant/route.js`

```js
import { createFetchHandler } from "@penguinai/ai-assistant";

const handler = createFetchHandler({
  routes: [{ path: "/orders", description: "Your orders" }],
});
export { handler as GET, handler as POST };
```

`createFetchHandler` also works with Remix, Hono, Bun, Deno and Cloudflare Workers (pass
`apiKey` and `baseUrl` as options where there's no `process.env`).

Only the chat, the current page and the chosen AI come from the browser. Pages, vehicles and role come from
your server, so a visitor can't widen what the assistant may do.

## 4. Add the widget

**With a bundler (React, Vue, Svelte, plain JS)**

```js
import { mountAssistant } from "@penguinai/ai-assistant/widget";

mountAssistant({
  endpoint: "/api/assistant",
  title: "Acme assistant",
  accentColor: "#0a66c2",
  onAction(action) {
    if (action.type === "navigate") {
      router.push(action.path);           // use your router instead of a full page load
      return true;                        // handled
    }
    if (action.type === "start_mission") {
      // the visitor has already confirmed; call your backend, which calls Penguin AI's vehicle API
      startMission(action.vehicleId, action.mission);
      return true;
    }
  },
});
```

In React, call it once in a `useEffect` and `destroy()` it on cleanup.

**With a script tag**

```html
<script src="/vendor/penguin-ai-assistant/widget.js"></script>
<script>
  PenguinAssistant.mountAssistant({ endpoint: "/api/assistant" });
</script>
```

(Copy `node_modules/@penguinai/ai-assistant/src/widget.js` into your static files.)

### Choosing the AI

When the panel opens, the widget asks your route which AIs are available and shows a **Choose
your AI** screen. The visitor's pick is remembered in their browser, shown in the header (click
it to switch), and each answer is labelled with the AI that wrote it.

- Only one AI turned on: no picker, it's used straight away.
- `providers: ["gemini", "claude"]`: offer only some of them.
- `defaultProvider: "gemini"`: start with one (the visitor can still switch).
- `askProvider: false`: never ask; use Penguin AI's default AI.
- `widget.chooseProvider("claude")`: switch from your own UI. `onProviderChange(id)` tells you
  when the visitor switches.

### When the visitor uses their own AI account

Penguin AI can set an AI to run on **each visitor's own account** (it's marked `needsKey`). When a
visitor picks it, the widget shows **Connect your Gemini account** with the steps for that AI:

1. Open the AI's console (a link: Google AI Studio, the OpenAI platform or the Claude Console)
   and sign in. Paid plans such as ChatGPT Plus or claude.ai Pro don't include API use; the steps
   say so.
2. Create an API key and copy it.
3. Paste it and press **Connect**. The key is checked (without using any tokens) before chatting
   starts.

After that every message goes to the visitor's own account, and they pay their AI for it.

- **With `getUser`** (recommended when your users sign in):
  `createAssistantHandler({ getUser: (req) => req.user.email, ... })`. The widget's **Connect on
  Penguin AI** button then opens Penguin AI's own page in a small window, where the user types the
  key and a nickname. **The key never touches your site**, neither its page, its scripts nor its
  server. Penguin AI saves it encrypted under that email, so it works on any device they sign in
  on, and **Disconnect deletes the key and the email** from Penguin AI. Take the email from your
  session, never from the request body. Users must allow pop-ups from your site if their browser
  asks.
- Without `getUser`, the key is kept in the browser tab (sessionStorage), or on the device if the
  visitor ticks **Remember on this device** (localStorage). Disconnect forgets it.
- **Nicknames:** the Connect form has an optional **Nickname** ("My work Gemini"), and the picker
  has **Nickname** to change it. The widget then uses it everywhere instead of the AI's name:
  the AI switch button, the reply labels and "My work Gemini is thinking…". With `getUser` it's
  typed on Penguin AI's page and saved with the key; without it, kept in the browser.
- It's sent with each message through your route to Penguin AI and used for that call only: neither
  this package nor Penguin AI stores or logs it. (With `getUser` no key passes through your route at all.)
  **Don't log request bodies on this route.**
- If the key stops working (revoked, deleted), the widget asks the visitor to connect again.
  Quota and plan problems are explained in the chat.
- Change or add the steps with `keyGuides: { gemini: { console, url, steps: [...] } }`.
- Keys in browser storage can be read by any script on your page, so keep third-party scripts on
  that page to ones you trust.
- To not accept visitors' keys at all: `createAssistantHandler({ allowVisitorKeys: false })`.
  Those AIs are then not offered.

Branding: the Penguin AI logo and red are the defaults. Use `logo: "/my-logo.svg"` and
`accentColor: "#0a66c2"` for your own.

### Actions

| `type` | Fields | Default if `onAction` doesn't return `true` |
|---|---|---|
| `navigate` | `path` | `window.location.assign(path)` |
| `select_vehicle` | `vehicleId`, `vehicleName` | nothing |
| `open_planner` | `vehicleId?`, `vehicleName?` | nothing |
| `start_mission` | `vehicleId`, `vehicleName`, `mission` (a name, as the user said it) | asks the visitor first; without `onAction` it says the site can't do that |
| `stop_mission` | `vehicleId`, `vehicleName` | same as above |

Paths and vehicles are always ones your server listed.

### Widget options

`endpoint`, `title`, `logo`, `accentColor`, `greeting`, `placeholder`, `pickerTitle`,
`providers`, `defaultProvider`, `askProvider`, `keyGuides`, `offset: { bottom, right }`, `onProviderChange(id)`, `container`, `headers()`
(e.g. a CSRF token), `onAction(action)`, `confirm(text, action)` (default `window.confirm`),
`navigate(path)`. `mountAssistant` returns `{ open, close, ask, chooseProvider, getProvider,
destroy }`.

## Using the client directly

```js
const { createAssistantClient } = require("@penguinai/ai-assistant");
const assistant = createAssistantClient(); // reads PENGUIN_AI_API_KEY and PENGUIN_AI_URL
const { providers } = await assistant.listProviders(); // [{ id: "gemini", label: "Gemini" }, ...]
const { reply, actions, suggestions, provider } = await assistant.assist({
  provider: "gemini",                                     // omit for the default AI
  messages: [{ role: "user", content: "show my orders" }],
  routes: [{ path: "/orders", description: "Orders" }],
});
```

## Errors your visitors may see

| Status | Meaning |
|---|---|
| 429 | Your key's rate limit was reached; wait a minute |
| 500 | The key was rejected (details are logged on your server, not shown) |
| 502 / 504 | The assistant is unavailable or slow; try again |
