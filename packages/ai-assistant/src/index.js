// Server half of @penguinai/ai-assistant. Runs on the customer's backend, where the API key
// stays secret, and calls Penguin AI's ai-services. The browser widget (./widget) talks only to the
// customer's own route built with createAssistantHandler / createFetchHandler.
"use strict";

const DEFAULT_TIMEOUT_MS = 60 * 1000;
const KEY_PATTERN = /^bsk_[a-f0-9]{8}_[a-f0-9]{48}$/;

class AssistantError extends Error {
  constructor(message, status, code) {
    super(message);
    this.name = "AssistantError";
    this.status = status;
    // e.g. "provider_key_invalid": about the visitor's own AI account, safe to show them
    this.code = code;
  }
}

const inBrowser = () => typeof window !== "undefined" && typeof document !== "undefined";

const createAssistantClient = ({
  apiKey = process.env.PENGUIN_AI_API_KEY,
  baseUrl = process.env.PENGUIN_AI_URL,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  fetch: fetchImpl = globalThis.fetch,
} = {}) => {
  if (inBrowser()) {
    throw new AssistantError(
      "createAssistantClient runs on your server only: an API key in browser code is visible to every visitor. Use @penguinai/ai-assistant/widget in the browser.",
      0
    );
  }
  if (!apiKey) throw new AssistantError("apiKey is required (or set PENGUIN_AI_API_KEY)", 0);
  if (!KEY_PATTERN.test(apiKey)) throw new AssistantError("apiKey doesn't look like a Penguin AI key (bsk_...)", 0);
  if (!baseUrl) throw new AssistantError("baseUrl is required (or set PENGUIN_AI_URL)", 0);
  if (typeof fetchImpl !== "function") throw new AssistantError("No fetch available: use Node 18+ or pass fetch", 0);

  const base = String(baseUrl).replace(/\/+$/, "");
  const url = `${base}/v1/assist`;

  // user: the signed-in user's email. Penguin AI saves their own AI keys under it (encrypted)
  // and deletes both when they disconnect. Sent server to server only.
  const request = async (target, init, user) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    let response;
    try {
      response = await fetchImpl(target, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${apiKey}`,
          ...(user && { "X-Penguin-User": String(user) }),
        },
        signal: controller.signal,
      });
    } catch (err) {
      throw new AssistantError(
        err.name === "AbortError" ? "The assistant took too long to answer" : `Couldn't reach the assistant: ${err.message}`,
        504
      );
    } finally {
      clearTimeout(timer);
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new AssistantError(data.error || `The assistant answered ${response.status}`, response.status, data.code);
    }
    return data;
  };

  // The AIs Penguin AI has turned on for you: { providers: [{ id, label, needsKey, connected? }],
  // default, storesKeys }. With user, connected says which of their own AI accounts are saved.
  const listProviders = async ({ user } = {}) => {
    const data = await request(`${base}/v1/providers`, { method: "GET" }, user);
    return {
      providers: (Array.isArray(data.providers) ? data.providers : []).map((p) => ({
        id: p.id,
        label: p.label,
        needsKey: Boolean(p.needsKey),
        ...(p.needsKey && typeof p.connected === "boolean" && { connected: p.connected }),
        ...(typeof p.keyHint === "string" && { keyHint: p.keyHint }),
        ...(typeof p.nickname === "string" && p.nickname && { nickname: p.nickname }),
      })),
      default: typeof data.default === "string" ? data.default : null,
      storesKeys: data.storesKeys === true,
    };
  };

  // messages: [{ role: "user" | "assistant", content }], last one from the user
  // provider: which AI answers ("llama", "claude", "gemini", "openai"); omit for the default
  // routes: [{ path, description }] pages the assistant may open
  // vehicles: [{ id, name }] vehicles the signed-in user may act on (optional)
  // providerKey: the visitor's own key, for AIs that run on the visitor's account (needsKey)
  // user: the signed-in user's email; their saved key is used when providerKey is absent
  const assist = async ({ messages, provider, providerKey, routes = [], vehicles = [], currentPath = "", role = "", user }) => {
    const data = await request(url, {
      method: "POST",
      body: JSON.stringify({
        messages,
        provider,
        ...(providerKey && { credentials: { apiKey: providerKey } }),
        context: { routes, vehicles, currentPath, role },
      }),
    }, user);
    return {
      reply: String(data.reply || ""),
      actions: Array.isArray(data.actions) ? data.actions : [],
      suggestions: Array.isArray(data.suggestions) ? data.suggestions : [],
      provider: typeof data.provider === "string" ? data.provider : null,
    };
  };

  // Checks a visitor's key with the AI without spending tokens; throws AssistantError (code
  // "provider_key_invalid", "provider_model_unavailable", "provider_quota") when it won't work
  const verifyProviderKey = async ({ provider, providerKey }) => {
    await request(`${base}/v1/verify`, {
      method: "POST",
      body: JSON.stringify({ provider, credentials: { apiKey: providerKey } }),
    });
    return { ok: true };
  };

  // A one-time link to Penguin AI's own Connect page, where the user types their key (it never
  // passes through your site). origin: your site's origin, told when they're connected.
  const createConnectSession = async ({ provider, user, origin }) => {
    const data = await request(`${base}/v1/connect-sessions`, {
      method: "POST",
      body: JSON.stringify({ provider, ...(origin && { origin }) }),
    }, user);
    return { url: String(data.url || ""), expiresAt: Number(data.expiresAt) || 0 };
  };

  // Renames a user's connected AI; an empty nickname goes back to the AI's own name
  const renameProviderKey = async ({ provider, nickname, user }) => {
    const data = await request(`${base}/v1/credentials`, {
      method: "PATCH",
      body: JSON.stringify({ provider, nickname: nickname || "" }),
    }, user);
    return { ok: true, provider: data.provider, last4: data.last4, nickname: data.nickname || "" };
  };

  // Deletes a user's saved key and, with it, their email: one AI, or all of theirs without provider
  const deleteProviderKey = async ({ provider, user } = {}) => {
    const data = await request(`${base}/v1/credentials`, {
      method: "DELETE",
      body: JSON.stringify(provider ? { provider } : {}),
    }, user);
    return { ok: true, deleted: Number(data.deleted) || 0 };
  };

  return { assist, listProviders, verifyProviderKey, renameProviderKey, deleteProviderKey, createConnectSession };
};

// What the browser may send: only the chat and the page it's on. Pages, vehicles and role come
// from your server (options and getContext), so a visitor can't widen what the assistant may do.
const cleanBrowserBody = (body) => ({
  messages: (Array.isArray(body?.messages) ? body.messages : [])
    .filter((m) => (m?.role === "user" || m?.role === "assistant") && typeof m.content === "string")
    .slice(-12)
    .map((m) => ({ role: m.role, content: m.content.slice(0, 4000) })),
  currentPath: typeof body?.currentPath === "string" ? body.currentPath.slice(0, 200) : "",
  provider: typeof body?.provider === "string" && /^[a-z0-9_-]{1,20}$/.test(body.provider) ? body.provider : undefined,
  // The visitor's own AI key (only for AIs that need one); passed on, never stored or logged
  providerKey: typeof body?.providerKey === "string" && body.providerKey.length <= 400 ? body.providerKey.trim() : undefined,
  verify: body?.verify === true,
  // What the visitor calls this AI ("My work Gemini"); shown in the widget instead of its name
  nickname: typeof body?.nickname === "string" ? body.nickname.slice(0, 80) : undefined,
  rename: body?.rename === true,
  connectSession: body?.connectSession === true,
  origin: typeof body?.origin === "string" && /^https?:\/\/[A-Za-z0-9.-]+(:\d{1,5})?$/.test(body.origin) ? body.origin : undefined,
  // disconnect deletes the user's saved key and their email in Penguin AI
  disconnect: body?.disconnect === true,
});

// The signed-in user's email, from options.getUser(req) (a string or { email }); never from the
// browser. Without it, visitors' keys stay in their browser as before.
const userFor = async (options, req) => {
  if (typeof options.getUser !== "function") return undefined;
  const found = await options.getUser(req);
  const email = typeof found === "string" ? found : found?.email;
  return typeof email === "string" && email.trim() ? email.trim().toLowerCase() : undefined;
};

// Maps errors to what a visitor should see; key problems are logged, not shown
const publicError = (err) => {
  // About the visitor's own AI account (bad key, quota...): their message is meant for them
  if (typeof err.code === "string" && err.code.startsWith("provider_")) {
    return { status: err.status, error: err.message, code: err.code };
  }
  if (err.status === 401 || err.status === 403) {
    console.error("[@penguinai/ai-assistant] The API key was rejected: check PENGUIN_AI_API_KEY.");
    return { status: 500, error: "The assistant isn't set up correctly." };
  }
  if (err.status === 429) return { status: 429, error: "Too many requests. Please wait a minute and try again." };
  if (err.status === 400) return { status: 400, error: err.message };
  console.error("[@penguinai/ai-assistant]", err.message);
  return { status: 502, error: "The assistant is unavailable right now. Please try again." };
};

const runAssist = async (client, options, body, req) => {
  const { messages, currentPath, provider, providerKey: sentKey, verify, disconnect, rename, nickname, connectSession, origin } = cleanBrowserBody(body);
  const allowKeys = options.allowVisitorKeys !== false;
  try {
    const user = await userFor(options, req);
    // With a signed-in user, keys are typed on Penguin AI's own page: never take one from the page here
    const providerKey = user ? undefined : sentKey;
    if (connectSession) {
      if (!allowKeys) return { status: 403, body: { error: "This site doesn't accept personal AI keys." } };
      if (!user) return { status: 400, body: { error: "Sign in to connect your own AI account." } };
      return { status: 200, body: await client.createConnectSession({ provider, user, origin }) };
    }
    if (disconnect) {
      if (!user) return { status: 200, body: { ok: true, deleted: 0 } };
      return { status: 200, body: await client.deleteProviderKey({ provider, user }) };
    }
    if (rename) {
      // Without getUser the widget keeps nicknames in the browser and never asks here
      if (!user) return { status: 200, body: { ok: true, stored: false } };
      return { status: 200, body: await client.renameProviderKey({ provider, nickname: nickname || "", user }) };
    }
    if (verify) {
      if (!allowKeys) return { status: 403, body: { error: "This site doesn't accept personal AI keys." } };
      if (user) {
        return { status: 400, body: { error: "Connect on the Penguin AI page: keys aren't taken through this site.", code: "use_connect_page" } };
      }
      await client.verifyProviderKey({ provider, providerKey });
      return { status: 200, body: { ok: true, stored: false } };
    }
    if (!messages.length) return { status: 400, body: { error: "messages are required" } };
    const extra = (await options.getContext?.(req)) || {};
    const result = await client.assist({
      messages,
      currentPath,
      provider,
      providerKey: allowKeys ? providerKey : undefined,
      routes: extra.routes || options.routes || [],
      vehicles: extra.vehicles || options.vehicles || [],
      role: extra.role || "",
      user,
    });
    return { status: 200, body: result };
  } catch (err) {
    const { status, error, code } = publicError(err);
    return { status, body: { error, ...(code && { code }) } };
  }
};

// GET on the same route: which AIs the widget should offer
const runProviders = async (client, options = {}, req) => {
  try {
    const listed = await client.listProviders({ user: await userFor(options, req) });
    // allowVisitorKeys: false hides the AIs that need a visitor's own key
    if (options.allowVisitorKeys === false) listed.providers = listed.providers.filter((p) => !p.needsKey);
    return { status: 200, body: listed };
  } catch (err) {
    const { status, error } = publicError(err);
    return { status, body: { error } };
  }
};

const readNodeBody = (req) =>
  req.body !== undefined
    ? Promise.resolve(typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body)
    : new Promise((resolve, reject) => {
        let raw = "";
        req.on("data", (chunk) => {
          raw += chunk;
          if (raw.length > 256 * 1024) {
            reject(new AssistantError("Request too large", 413));
            req.destroy();
          }
        });
        req.on("end", () => {
          try {
            resolve(JSON.parse(raw || "{}"));
          } catch {
            reject(new AssistantError("Body must be JSON", 400));
          }
        });
        req.on("error", reject);
      });

// For Express, Fastify (with a JSON body), Connect or plain Node http. Mount it for GET (the
// list of AIs the widget offers) and POST (chat):
//   app.all("/api/assistant", express.json(), createAssistantHandler({ routes, getContext }))
// getContext(req) can return { vehicles, role, routes } for the signed-in user; put your own
// login check in front of this route so only your users can use (and spend) your key.
// getUser(req) returns the signed-in user's email: then the keys visitors connect for their own
// AI accounts are saved in Penguin AI (encrypted) instead of their browser, and Disconnect
// deletes the key and the email.
const createAssistantHandler = (options = {}) => {
  const client = options.client || createAssistantClient(options);
  return async (req, res) => {
    let result;
    try {
      result =
        req.method === "GET"
          ? await runProviders(client, options, req)
          : await runAssist(client, options, await readNodeBody(req), req);
    } catch (err) {
      result = { status: err.status || 400, body: { error: err.message } };
    }
    res.statusCode = result.status;
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-store");
    res.end(JSON.stringify(result.body));
  };
};

// For Fetch-style servers (Next.js route handlers, Remix, Hono, Cloudflare Workers, Deno, Bun):
//   const handler = createFetchHandler({ routes }); export { handler as GET, handler as POST }
const createFetchHandler = (options = {}) => {
  const client = options.client || createAssistantClient(options);
  return async (request) => {
    if (request.method === "GET") {
      const listed = await runProviders(client, options, request);
      return new Response(JSON.stringify(listed.body), {
        status: listed.status,
        headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
      });
    }
    let body;
    try {
      body = await request.json();
    } catch {
      body = null;
    }
    const result = body
      ? await runAssist(client, options, body, request)
      : { status: 400, body: { error: "Body must be JSON" } };
    return new Response(JSON.stringify(result.body), {
      status: result.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  };
};

module.exports = { createAssistantClient, createAssistantHandler, createFetchHandler, AssistantError };
