"""HTTP entry point (FastAPI). Callers authenticate with "Authorization: Bearer <token>":
  - the BotControl webapp server, with the shared AI_SERVICES_TOKEN
  - other websites' servers, with a customer API key (bsk_..., see api_keys.py), rate-limited per key
  GET  /health        -> { ok, providers }
  GET  /v1/providers  -> { providers: [{ id, label, needsKey }], default }   AIs a visitor can pick
  POST /v1/assist     -> { reply, actions, suggestions, model, provider }   (see assistant.py);
                         body.provider picks the AI, otherwise the default one answers;
                         AIs with needsKey also need body.credentials.apiKey (the visitor's key)
  POST /v1/verify     -> { ok: true }   checks a visitor's key: { provider, credentials: { apiKey } }
  PATCH  /v1/credentials -> { ok, provider, last4, nickname }  renames: { provider, nickname }
  DELETE /v1/credentials -> { ok, deleted }          deletes a user's saved key: { provider } (or all)
  POST /v1/connect-sessions -> { url, expiresAt }    a one-time link to Penguin AI's own Connect page
  GET  /connect/<token>  (no auth: the token)         the page where the user types their key
  POST /connect/<token>  { apiKey, nickname }         checks and saves it (see connect_page.py)

The calling server names the signed-in user with the X-Penguin-User header (their email). With
it, /v1/providers says which AIs that user has connected, and /v1/assist uses their saved key, so
the browser never holds it. Saved keys are encrypted with KEY_ENCRYPTION_SECRET (see
user_keys.py); disconnecting deletes the key and the email.

Responses and errors are the same as the Node version of this service, so the
@penguinai/ai-assistant package and the BotControl webapp work unchanged.
Visitor keys are used for that one request only: never stored, never logged."""
import hmac
import json
from contextlib import asynccontextmanager
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from .api_keys import open_key_store
from .assistant import Assistant, js_str
from .env import log
from .errors import ProviderError, RequestError
from .connect_page import ConnectSessions, clean_origin, origin_of, page_headers, render_page, same_origin
from .user_keys import NICKNAME_MAX, clean_email, clean_nickname, open_user_keys

_UNSET = object()

MAX_BODY_BYTES = 256 * 1024
KEY_SHAPE = re.compile(r"^[\x21-\x7e]{10,400}$")  # printable, no spaces
MAX_LEFT = -1  # a non-key problem (quota, model): doesn't use up the link
ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]


@dataclass
class Providers:
    """list: [{id, label, needsKey}], default_id, assistant_for(id), needs_key(id),
    assistant_with_key(id, key), verify_key(id, key)."""

    list: list
    default_id: str
    assistant_for: Callable[[str], Any]
    needs_key: Callable[[str], bool] = lambda _id: False
    assistant_with_key: Callable[[str, str], Any] | None = None
    verify_key: Callable[[str, str], Any] | None = None


def single_provider(assistant: Any, model: str | None) -> Providers:
    """For a single model: every request goes to this assistant."""
    return Providers(
        list=[{"id": "default", "label": "Assistant", "model": model, "needsKey": False}],
        default_id="default",
        assistant_for=lambda provider_id: assistant if provider_id == "default" else None,
    )


class ApiError(Exception):
    def __init__(self, status: int, error: str, code: str | None = None, headers: dict | None = None):
        super().__init__(error)
        self.status, self.error, self.code, self.headers = status, error, code, headers or {}


def _json(status: int, body: Any, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store", **(headers or {})})


def same_secret(a: str, b: str) -> bool:
    return hmac.compare_digest(str(a).encode(), str(b).encode())


def visitor_key_from(body: dict) -> str | None:
    credentials = body.get("credentials") if isinstance(body.get("credentials"), dict) else {}
    key = credentials.get("apiKey")
    if key is None or key == "":
        return None
    if not isinstance(key, str) or not KEY_SHAPE.match(key.strip()):
        raise RequestError(400, "That doesn't look like an API key. Copy it again and paste the whole key.", "provider_key_invalid")
    return key.strip()


def visitor_key_error(err: Exception, label: str) -> RequestError:
    """What a provider's error means for a visitor using their own key."""
    status = err.provider_status if isinstance(err, ProviderError) else 0
    if status == 401:
        return RequestError(400, f"{label} didn't accept this API key. Check it and connect again.", "provider_key_invalid")
    if status in (403, 404):
        return RequestError(
            400,
            f"Your {label} account can't use the model this site uses yet. Check your plan or billing in {label}'s console.",
            "provider_model_unavailable",
        )
    if status == 429:
        return RequestError(
            429,
            f"Your {label} account hit its rate limit or quota. Wait a bit, or check usage and billing in {label}'s console.",
            "provider_quota",
        )
    return RequestError(502, f"{label} is unavailable right now. Please try again.", "provider_unavailable")


class KeyLimiter:
    """Fixed one-minute windows per key."""

    def __init__(self, now: Callable[[], float] = time.monotonic):
        self._windows: dict[str, list] = {}
        self._now = now

    def allow(self, record: dict) -> bool:
        now = self._now()
        window = self._windows.get(record["id"])
        if not window or window[1] <= now:
            window = [0, now + 60]
            self._windows[record["id"]] = window
        window[0] += 1
        return window[0] <= (record.get("rateLimitPerMinute") or 30)


@dataclass
class Caller:
    internal: bool
    customer: dict | None


async def read_json(request: Request) -> dict:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise RequestError(413, "Request body too large")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            raise RequestError(413, "Request body too large")
    try:
        body = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        raise RequestError(400, "Body must be JSON") from None
    return body if isinstance(body, dict) else {}


def create_app(
    token: str | None = None,
    assistant: Any = None,
    model: str | None = None,
    providers: Providers | None = None,
    key_store: Any = None,
    user_keys: Any = _UNSET,
    sessions: ConnectSessions | None = None,
    public_url: str | None = None,
) -> FastAPI:
    token = os.environ.get("AI_SERVICES_TOKEN") if token is None else token
    if not token:
        raise ValueError("AI_SERVICES_TOKEN is required")
    providers = providers or single_provider(assistant, model)
    key_store = key_store if key_store is not None else open_key_store()
    # None: users' keys aren't saved here and stay in their browser (no KEY_ENCRYPTION_SECRET)
    user_keys = open_user_keys() if user_keys is _UNSET else user_keys
    limiter = KeyLimiter()
    sessions = sessions or ConnectSessions()
    # Where browsers reach this server (the Connect page's links); default: as the caller reached it
    public_url = (public_url if public_url is not None else os.environ.get("PUBLIC_URL") or "").rstrip("/")
    public_list = [{"id": p["id"], "label": p["label"], "needsKey": bool(p.get("needsKey"))} for p in providers.list]
    labels = {p["id"]: p["label"] for p in providers.list}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await key_store.close()
        if user_keys is not None:
            await user_keys.close()

    app = FastAPI(title="Penguin AI ai-services", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.key_store = key_store

    @app.exception_handler(ApiError)
    async def api_error(_request: Request, err: ApiError):
        return _json(err.status, {"error": err.error, **({"code": err.code} if err.code else {})}, err.headers)

    async def authenticate(request: Request) -> Caller:
        auth = request.headers.get("authorization", "")
        presented = auth[7:].strip() if auth.startswith("Bearer ") else ""
        if presented and same_secret(presented, token):
            return Caller(internal=True, customer=None)
        try:
            customer = await key_store.verify(presented)
        except Exception as err:  # noqa: BLE001 - the database is unreachable, not a bad key
            log("Couldn't check the API key:", err)
            raise ApiError(503, "The assistant can't check API keys right now. Please try again shortly.") from None
        if not customer:
            raise ApiError(401, "Invalid or revoked API key")
        return Caller(internal=False, customer=customer)

    def site_of(caller: Caller) -> str:
        return caller.customer["id"] if caller.customer else "internal"

    def user_of(request: Request) -> str | None:
        """The signed-in user's email, as the calling server sent it; None when it sent none."""
        raw = request.headers.get("x-penguin-user")
        if raw is None or raw.strip() == "":
            return None
        email = clean_email(raw)
        if not email:
            raise RequestError(400, "X-Penguin-User must be the signed-in user's email address", "user_invalid")
        return email

    def within_limit(caller: Caller) -> None:
        if caller.customer and not limiter.allow(caller.customer):
            raise ApiError(429, "Rate limit reached for this API key. Try again in a minute.", headers={"Retry-After": "60"})

    @app.get("/health")
    async def health():
        return _json(200, {"ok": True, "providers": [p["id"] for p in providers.list]})

    @app.get("/v1/providers")
    async def list_providers(request: Request, caller: Caller = Depends(authenticate)):
        try:
            email = user_of(request)
        except RequestError as err:
            return _json(err.status, {"error": str(err), "code": err.code})
        if user_keys is None or not email:
            return _json(200, {"providers": public_list, "default": providers.default_id, "storesKeys": False})
        try:
            connected = await user_keys.connected(site_of(caller), email)
        except Exception as err:  # noqa: BLE001 - still list the AIs; the user can reconnect
            log("Couldn't read saved user keys:", err)
            connected = {}
        def with_saved(p):
            saved = connected.get(p["id"])
            if not saved:
                return {**p, "connected": False}
            return {**p, "connected": True, "keyHint": saved["last4"], **({"nickname": saved["nickname"]} if saved["nickname"] else {})}

        listed = [with_saved(p) if p["needsKey"] else p for p in public_list]
        return _json(200, {"providers": listed, "default": providers.default_id, "storesKeys": True})

    async def credentials(request: Request, caller: Caller, remove: bool = False, rename: bool = False):
        within_limit(caller)
        try:
            email = user_of(request)
            if user_keys is None:
                raise RequestError(501, "This assistant doesn't save users' AI keys (KEY_ENCRYPTION_SECRET isn't set)", "keys_not_saved")
            if not email:
                raise RequestError(400, "Say whose key this is: send the signed-in user's email in X-Penguin-User", "user_required")
            body = await read_json(request)
            provider_id = js_str(body.get("provider")).lower() if body.get("provider") not in (None, "") else None
            if provider_id is not None and not providers.needs_key(provider_id):
                raise RequestError(400, f"{js_str(body.get('provider'))[:40]!r} isn't an AI that uses the user's own key")
            site = site_of(caller)
            if remove:
                # Deletes the key and, with it, the user's email (one AI, or all of theirs)
                deleted = await user_keys.delete(site, email, provider_id)
                return _json(200, {"ok": True, "deleted": deleted})
            if provider_id is None:
                raise RequestError(400, "Which AI is this key for? Send provider.")
            label = labels.get(provider_id, provider_id)
            if rename:
                renamed = await user_keys.rename(site, email, provider_id, clean_nickname(body.get("nickname")))
                if not renamed:
                    raise RequestError(404, f"Connect your {label} account first.", "provider_key_required")
                return _json(200, {"ok": True, **renamed})
            # Saving: users type their key on Penguin AI's own page, never through the website
            raise RequestError(
                400,
                "Keys are entered on Penguin AI's Connect page: create a link with POST /v1/connect-sessions.",
                "use_connect_page",
            )
        except RequestError as err:
            return _json(err.status, {"error": str(err), **({"code": err.code} if err.code else {})})
        except Exception as err:  # noqa: BLE001 - the database; never log the key or the body
            log("Couldn't save or delete a user's key:", err)
            return _json(503, {"error": "Couldn't save your key right now. Please try again shortly."})

    @app.post("/v1/credentials")
    async def save_credentials(request: Request, caller: Caller = Depends(authenticate)):
        return await credentials(request, caller, remove=False)

    @app.patch("/v1/credentials")
    async def rename_credentials(request: Request, caller: Caller = Depends(authenticate)):
        return await credentials(request, caller, rename=True)

    @app.delete("/v1/credentials")
    async def delete_credentials(request: Request, caller: Caller = Depends(authenticate)):
        return await credentials(request, caller, remove=True)

    async def handle(request: Request, caller: Caller, verify: bool):
        within_limit(caller)
        provider_id = providers.default_id
        try:
            body = await read_json(request)
            if body.get("provider") not in (None, ""):
                provider_id = js_str(body["provider"]).lower()
            if not any(p["id"] == provider_id for p in public_list):
                available = ", ".join(p["id"] for p in public_list)
                raise RequestError(400, f'Unknown AI "{js_str(body.get("provider"))[:40]}". Available: {available}')
            label = labels.get(provider_id, provider_id)
            site = {"name": caller.customer["name"]} if caller.customer else None

            if verify:
                if not providers.needs_key(provider_id):
                    return _json(200, {"ok": True})
                key = visitor_key_from(body)
                if not key:
                    raise RequestError(400, f"Paste your {label} API key first.", "provider_key_required")
                try:
                    await providers.verify_key(provider_id, key)
                except Exception as err:
                    raise visitor_key_error(err, label) from None
                return _json(200, {"ok": True})

            if providers.needs_key(provider_id):
                key = visitor_key_from(body)
                saved = False
                email = user_of(request)
                if not key and user_keys is not None and email:
                    try:
                        key = await user_keys.get(site_of(caller), email, provider_id)
                    except Exception as err:  # noqa: BLE001
                        log("Couldn't read a user's saved key:", err)
                        raise RequestError(503, "Couldn't load your saved key right now. Please try again shortly.") from None
                    saved = bool(key)
                if not key:
                    raise RequestError(400, f"Connect your {label} account to chat with {label}.", "provider_key_required")
                chosen = providers.assistant_with_key(provider_id, key)
                try:
                    # A customer's own site, not BotControl: the prompt names their site instead
                    result = await chosen.assist(body, site=site)
                except RequestError:
                    raise  # our own validation (e.g. bad messages)
                except Exception as err:
                    problem = visitor_key_error(err, label)
                    if saved and problem.code == "provider_key_invalid":
                        problem = RequestError(400, f"Your saved {label} key doesn't work any more. Disconnect {label} and connect again.", "provider_key_invalid")
                    raise problem from None
                return _json(200, {**result, "provider": provider_id})

            chosen = providers.assistant_for(provider_id)
            return _json(200, {**(await chosen.assist(body, site=site)), "provider": provider_id})
        except RequestError as err:
            return _json(err.status, {"error": str(err), **({"code": err.code} if err.code else {})})
        except Exception as err:  # noqa: BLE001 - visitor-key failures are mapped above; this is our own provider
            log(f"{provider_id} failed:", err)
            return _json(502, {"error": "The assistant model is unavailable right now"})

    @app.post("/v1/assist")
    async def assist(request: Request, caller: Caller = Depends(authenticate)):
        return await handle(request, caller, verify=False)

    @app.post("/v1/verify")
    async def verify(request: Request, caller: Caller = Depends(authenticate)):
        return await handle(request, caller, verify=True)

    @app.post("/v1/connect-sessions")
    async def connect_session(request: Request, caller: Caller = Depends(authenticate)):
        within_limit(caller)
        try:
            if user_keys is None:
                raise RequestError(501, "This assistant doesn't save users' AI keys (KEY_ENCRYPTION_SECRET isn't set)", "keys_not_saved")
            email = user_of(request)
            if not email:
                raise RequestError(400, "Say who is connecting: send the signed-in user's email in X-Penguin-User", "user_required")
            body = await read_json(request)
            provider_id = js_str(body.get("provider")).lower()
            if not providers.needs_key(provider_id):
                raise RequestError(400, f"{provider_id[:40]!r} isn't an AI that uses the user's own key")
            origin = clean_origin(body.get("origin"))
            token, expires = sessions.create(site_of(caller), email, provider_id, origin)
            base = public_url or str(request.base_url).rstrip("/")
            return _json(200, {"url": f"{base}/connect/{token}", "expiresAt": int(expires)})
        except RequestError as err:
            return _json(err.status, {"error": str(err), **({"code": err.code} if err.code else {})})

    @app.get("/connect/{token}", include_in_schema=False)
    async def connect_page(token: str):
        session = sessions.get(token)
        label = labels.get(session["provider"], session["provider"]) if session else "your AI"
        page, nonce = render_page(session, label, NICKNAME_MAX)
        return HTMLResponse(page, status_code=200 if session else 410, headers=page_headers(nonce))

    @app.post("/connect/{token}", include_in_schema=False)
    async def connect_submit(token: str, request: Request):
        own = [public_url and origin_of(public_url), origin_of(str(request.base_url))]
        if not same_origin(request.headers.get("origin"), own):
            return _json(403, {"error": "Connect on the Penguin AI page."})
        session = sessions.get(token)
        if not session or user_keys is None:
            return _json(410, {"error": "This link has expired. Close this window and press Connect in the assistant again.", "expired": True})
        label = labels.get(session["provider"], session["provider"])
        try:
            body = await read_json(request)
        except RequestError as err:
            return _json(err.status, {"error": str(err)})
        key = body.get("apiKey").strip() if isinstance(body.get("apiKey"), str) and len(body["apiKey"]) <= 400 else ""
        if not key:
            return _json(400, {"error": f"Paste your {label} API key first."})
        try:
            await providers.verify_key(session["provider"], key)
        except Exception as err:  # noqa: BLE001 - never log the key
            problem = visitor_key_error(err, label)
            left = sessions.failed(token) if problem.code == "provider_key_invalid" else MAX_LEFT
            if left == 0:
                return _json(410, {"error": f"{problem} Too many tries: close this window and press Connect again.", "expired": True})
            return _json(problem.status, {"error": str(problem), **({"code": problem.code} if problem.code else {})})
        try:
            saved = await user_keys.save(session["site"], session["email"], session["provider"], key, clean_nickname(body.get("nickname")))
        except Exception as err:  # noqa: BLE001
            log("Couldn't save a user's key:", err)
            return _json(503, {"error": "Couldn't save your key right now. Please try again shortly."})
        sessions.finish(token)
        return _json(200, {"ok": True, **saved})

    # Anything else: callers still authenticate first (401 before 404), as before
    @app.api_route("/{rest:path}", methods=ALL_METHODS, include_in_schema=False)
    async def not_found(caller: Caller = Depends(authenticate)):
        within_limit(caller)
        return _json(404, {"error": "Not found"})

    return app


def build_from_env() -> FastAPI:
    """The app as `python -m app` runs it: settings from ai-services/.env and the environment."""
    from .providers import load_providers

    loaded = load_providers(os.environ)
    assistants = {p["id"]: Assistant(loaded.get(p["id"])) for p in loaded.list if not p["needsKey"]}

    async def verify_key(provider_id: str, key: str):
        return await loaded.client_with_key(provider_id, key).verify()

    providers = Providers(
        list=loaded.list,
        default_id=loaded.default_id,
        assistant_for=assistants.get,
        needs_key=loaded.needs_key,
        # A fresh client per request, on the visitor's own account
        assistant_with_key=lambda provider_id, key: Assistant(loaded.client_with_key(provider_id, key)),
        verify_key=verify_key,
    )
    app = create_app(providers=providers)
    names = ", ".join(f"{p['id']} ({p['model']}{', visitor keys' if p['needsKey'] else ''})" for p in loaded.list)
    keys_at = f"MongoDB ({os.environ.get('MONGODB_DB') or 'penguin_ai'}.apiKeys)" if os.environ.get("MONGODB_URI") else "keys.json"
    app.state.startup_line = f"AIs: {names}; default {loaded.default_id}; API keys in {keys_at}"
    return app
