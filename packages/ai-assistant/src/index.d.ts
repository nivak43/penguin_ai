export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface Route {
  /** Path the assistant may open, e.g. "/orders" */
  path: string;
  /** What the page is for, so the model knows when to open it */
  description: string;
}

export interface Vehicle {
  id: string;
  name: string;
}

export type AssistantAction =
  | { type: "navigate"; path: string }
  | { type: "select_vehicle"; vehicleId: string; vehicleName: string }
  | { type: "open_planner"; vehicleId?: string; vehicleName?: string }
  | { type: "start_mission"; vehicleId: string; vehicleName: string; mission: string }
  | { type: "stop_mission"; vehicleId: string; vehicleName: string };

export interface AssistResult {
  reply: string;
  actions: AssistantAction[];
  suggestions: string[];
  /** Which AI answered */
  provider: string | null;
}

export interface ProviderInfo {
  /** "llama" | "claude" | "gemini" | "openai" */
  id: string;
  /** Display name, e.g. "Gemini", "ChatGPT" */
  label: string;
  /** True when visitors use their own account (and API key) for this AI */
  needsKey: boolean;
  /** With a user: whether they have connected their own account (key saved in Penguin AI) */
  connected?: boolean;
  /** Last 4 characters of their saved key */
  keyHint?: string;
  /** What the user calls this AI, e.g. "My work Gemini" */
  nickname?: string;
}

export interface ClientOptions {
  /** Your Penguin AI API key (bsk_...). Defaults to process.env.PENGUIN_AI_API_KEY. Server only. */
  apiKey?: string;
  /** Penguin AI ai-services URL. Defaults to process.env.PENGUIN_AI_URL. */
  baseUrl?: string;
  /** Default 60000 */
  timeoutMs?: number;
  fetch?: typeof fetch;
}

export interface AssistRequest {
  messages: ChatMessage[];
  /** Which AI should answer; omit for the default */
  provider?: string;
  /** The visitor's own key, for AIs with needsKey */
  providerKey?: string;
  routes?: Route[];
  vehicles?: Vehicle[];
  currentPath?: string;
  role?: string;
  /** The signed-in user's email: their saved key is used when providerKey is absent */
  user?: string;
}

export interface AssistantClient {
  assist(request: AssistRequest): Promise<AssistResult>;
  /** The AIs Penguin AI turned on for your key */
  listProviders(request?: { user?: string }): Promise<{ providers: ProviderInfo[]; default: string | null; storesKeys: boolean }>;
  /** Checks a visitor's key without spending tokens; throws AssistantError with a code if it won't work */
  verifyProviderKey(request: { provider: string; providerKey: string }): Promise<{ ok: true }>;
  /** A one-time link to Penguin AI's own Connect page, where the user types their key */
  createConnectSession(request: { provider: string; user: string; origin?: string }): Promise<{ url: string; expiresAt: number }>;
  /** Sets the nickname of a user's connected AI ("" for the AI's own name) */
  renameProviderKey(request: { provider: string; nickname: string; user: string }): Promise<{ ok: true; provider: string; last4: string; nickname: string }>;
  /** Deletes a user's saved key and their email: one AI, or all of theirs without provider */
  deleteProviderKey(request: { provider?: string; user: string }): Promise<{ ok: true; deleted: number }>;
}

export interface Context {
  routes?: Route[];
  vehicles?: Vehicle[];
  role?: string;
}

export interface HandlerOptions<Req = unknown> extends ClientOptions {
  /** Pages the assistant may open on your site */
  routes?: Route[];
  /** Vehicles, if the same for everyone; otherwise return them from getContext */
  vehicles?: Vehicle[];
  /** Per-request context for the signed-in user (vehicles, role, routes) */
  getContext?: (req: Req) => Context | undefined | Promise<Context | undefined>;
  /**
   * The signed-in user's email (from your session, never from the browser). With it, users type
   * their AI key on Penguin AI's own Connect page (it never passes through your site); it's saved
   * there, encrypted, under that email, and Disconnect deletes the key and the email.
   */
  getUser?: (req: Req) => string | { email?: string } | null | undefined | Promise<string | { email?: string } | null | undefined>;
  /**
   * Let visitors use their own AI accounts for the AIs Penguin AI marks needsKey. Default true; their
   * keys pass through this route to Penguin AI (saved there only with getUser). false hides those AIs.
   */
  allowVisitorKeys?: boolean;
  /** Use an existing client instead of creating one */
  client?: AssistantClient;
}

export declare class AssistantError extends Error {
  status: number;
  /** "provider_key_invalid" | "provider_key_required" | "provider_model_unavailable" | "provider_quota" | ... */
  code?: string;
}

export declare function createAssistantClient(options?: ClientOptions): AssistantClient;

/** Express / Connect / Node http handler: mount for GET (AI list) and POST (chat), e.g. app.all(...) */
export declare function createAssistantHandler<Req = any>(
  options?: HandlerOptions<Req>
): (req: Req, res: any) => Promise<void>;

/** Fetch-style handler for GET (AI list) and POST (chat): Next.js, Remix, Hono, Workers, Bun, Deno */
export declare function createFetchHandler(
  options?: HandlerOptions<Request>
): (request: Request) => Promise<Response>;
