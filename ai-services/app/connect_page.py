"""Penguin AI's own Connect page: where users type their AI key (and a nickname), so the key goes
from their browser straight to Penguin AI and never passes through the website they're on.

1. The website's server asks for a connect session (POST /v1/connect-sessions) for its signed-in
   user (X-Penguin-User: their login email) and one AI. It gets a one-time link, valid 15 minutes.
2. The widget opens that link in a small Penguin AI window. The page (served from here, another
   origin, so the website's scripts can't read it) shows the steps, a key box and a nickname box.
3. The page posts the key to POST /connect/<token>. It's checked with the AI, saved encrypted
   under that site and email (user_keys.py), and the link stops working.
4. The window tells the widget "connected" (AI, nickname and last 4 characters only) and closes.

The link carries only a random token; the email and site come from the session, never from the
page. Sessions live in memory: with several ai-services instances, send a user's connect requests
to the same one (or they just open the window again)."""
import base64
import hashlib
import html
import json
import re
import secrets
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

SESSION_SECONDS = 15 * 60
MAX_ATTEMPTS = 5
MAX_SESSIONS = 10000
ORIGIN_PATTERN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")

LOGO = "data:image/png;base64," + base64.b64encode((Path(__file__).parent / "static" / "penguin-logo.png").read_bytes()).decode()

# How a user gets a key, per AI (same steps as the widget's)
GUIDES = {
    "gemini": {
        "console": "Google AI Studio",
        "url": "https://aistudio.google.com/apikey",
        "steps": [
            "Open Google AI Studio and sign in with your Google account.",
            "Click \u201cCreate API key\u201d (choose or create a Google Cloud project if asked), then copy the key.",
            "Paste the key below and press Connect. We check it before you start chatting.",
        ],
    },
    "openai": {
        "console": "the OpenAI platform",
        "url": "https://platform.openai.com/api-keys",
        "steps": [
            "Open the OpenAI platform and sign in. A ChatGPT Plus plan doesn't include API use: add a payment method or credits under Billing first.",
            "Go to API keys, click \u201cCreate new secret key\u201d and copy it (it starts with sk-).",
            "Paste the key below and press Connect. We check it before you start chatting.",
        ],
    },
    "claude": {
        "console": "the Claude Console",
        "url": "https://platform.claude.com/",
        "steps": [
            "Open the Claude Console and sign in (or sign up). A claude.ai Pro or Max plan doesn't include API use: add credits under Billing first.",
            "Go to API keys, click \u201cCreate key\u201d and copy it (it starts with sk-ant-).",
            "Paste the key below and press Connect. We check it before you start chatting.",
        ],
    },
}


def clean_origin(value) -> str | None:
    """The website's origin (https://app.example.com), used only as the target of the
    "connected" message; None when it isn't a plain origin."""
    text = str(value or "").strip().rstrip("/")
    return text if len(text) <= 300 and ORIGIN_PATTERN.match(text) else None


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ConnectSessions:
    """One-time connect links, kept by the SHA-256 of their token."""

    def __init__(self, now: Callable[[], float] = time.time):
        self.now = now
        self._by_digest: dict[str, dict] = {}

    def _purge(self) -> None:
        now = self.now()
        for digest in [d for d, s in self._by_digest.items() if s["expires"] <= now]:
            del self._by_digest[digest]

    def create(self, site: str, email: str, provider: str, origin: str | None) -> tuple[str, float]:
        self._purge()
        if len(self._by_digest) >= MAX_SESSIONS:
            oldest = min(self._by_digest, key=lambda d: self._by_digest[d]["expires"])
            del self._by_digest[oldest]
        token = secrets.token_urlsafe(32)
        expires = self.now() + SESSION_SECONDS
        self._by_digest[_digest(token)] = {
            "site": site, "email": email, "provider": provider, "origin": origin,
            "expires": expires, "attempts": 0,
        }
        return token, expires

    def get(self, token: str) -> dict | None:
        if not token or len(token) > 100:
            return None
        self._purge()
        return self._by_digest.get(_digest(token))

    def failed(self, token: str) -> int:
        """Counts a wrong key; after MAX_ATTEMPTS the link stops working. Returns attempts left."""
        session = self.get(token)
        if not session:
            return 0
        session["attempts"] += 1
        if session["attempts"] >= MAX_ATTEMPTS:
            del self._by_digest[_digest(token)]
            return 0
        return MAX_ATTEMPTS - session["attempts"]

    def finish(self, token: str) -> None:
        self._by_digest.pop(_digest(token), None)


def mask_email(email: str) -> str:
    """ann.smith@example.com -> an***@example.com: enough for the user to recognise their account."""
    name, _, domain = email.partition("@")
    return (name[:2] + "***" if len(name) > 2 else name[:1] + "***") + "@" + domain


def page_headers(nonce: str) -> dict:
    return {
        "Cache-Control": "no-store",
        "Content-Security-Policy": (
            f"default-src 'none'; img-src data:; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
            "connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
        ),
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
    }


STYLE = """
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#111827;background:#f3f4f6}
main{max-width:460px;margin:0 auto;padding:24px 20px}
header{display:flex;align-items:center;gap:10px;margin-bottom:16px}header img{width:40px;height:40px}
header b{font-size:17px}h1{font-size:19px;margin:0 0 6px}.who{color:#4b5563;font-size:13px;margin:0 0 14px}
.card{background:#fff;border-radius:12px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
ol{padding-left:20px;margin:0 0 16px}li{margin-bottom:6px}a{color:#e3262b}
label{display:block;font-weight:600;font-size:13px;margin:12px 0 4px}
input{width:100%;padding:10px 12px;border:1px solid #d1d5db;border-radius:8px;font:inherit}
input:focus{outline:2px solid #e3262b;border-color:transparent}
.hint{font-size:12px;color:#6b7280;margin:4px 0 0}.error{color:#b91c1c;font-size:13px;min-height:18px;margin-top:10px}
button{margin-top:14px;width:100%;padding:11px;border:none;border-radius:8px;background:#e3262b;color:#fff;font:inherit;font-weight:600;cursor:pointer}
button:disabled{opacity:.6;cursor:default}.privacy{font-size:12px;color:#6b7280;margin-top:16px}
.done{text-align:center;padding:24px 0}.done b{display:block;font-size:18px;margin-bottom:6px}
"""

SCRIPT = """
(function () {
  var cfg = JSON.parse(document.getElementById("cfg").textContent);
  var form = document.getElementById("f"), key = document.getElementById("key"), nick = document.getElementById("nick");
  var btn = document.getElementById("go"), err = document.getElementById("err");
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var value = key.value.trim();
    if (!value) { err.textContent = "Paste your " + cfg.label + " API key first."; key.focus(); return; }
    btn.disabled = true; btn.textContent = "Checking\\u2026"; err.textContent = "";
    fetch(location.pathname, {
      method: "POST", credentials: "omit", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ apiKey: value, nickname: nick.value })
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) { return { ok: res.ok, data: data }; });
    }).then(function (r) {
      if (!r.ok) {
        err.textContent = r.data.error || "Couldn't connect. Please try again.";
        btn.disabled = !!r.data.expired; btn.textContent = "Connect"; key.focus();
        return;
      }
      key.value = "";
      var msg = { type: "penguin-ai:connected", provider: r.data.provider, last4: r.data.last4, nickname: r.data.nickname || "" };
      if (window.opener && cfg.origin) { try { window.opener.postMessage(msg, cfg.origin); } catch (x) {} }
      document.getElementById("card").innerHTML = "";
      var done = document.createElement("div"); done.className = "done";
      var title = document.createElement("b"); title.textContent = "Connected to " + (r.data.nickname || cfg.label);
      done.appendChild(title);
      done.appendChild(document.createTextNode("You can close this window and chat in the assistant."));
      document.getElementById("card").appendChild(done);
      setTimeout(function () { window.close(); }, 1500);
    }).catch(function () {
      err.textContent = "Couldn't reach Penguin AI. Check your connection and try again.";
      btn.disabled = false; btn.textContent = "Connect";
    });
  });
  key.focus();
})();
"""


def render_page(session: dict | None, label: str, nickname_max: int) -> tuple[str, str]:
    """The Connect page (or a "link expired" page). Returns (html, nonce)."""
    nonce = secrets.token_urlsafe(16)
    e = html.escape
    head = (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="referrer" content="no-referrer"><title>Connect {e(label)} \u00b7 Penguin AI</title>'
        f'<style nonce="{nonce}">{STYLE}</style></head><body><main>'
        f'<header><img src="{LOGO}" alt=""><b>Penguin AI</b></header><div class="card" id="card">'
    )
    if not session:
        body = (
            "<h1>This link has expired</h1><p>Connect links work once, for 15 minutes. Close this window and "
            "press Connect in the assistant again.</p>"
        )
        return head + body + "</div></main></body></html>", nonce
    guide = GUIDES.get(session["provider"]) or {
        "console": f"{label}'s developer console",
        "url": "",
        "steps": [f"Sign in to {label}'s developer console and create an API key.", "Paste the key below and press Connect."],
    }
    steps = "".join(
        f"<li>{e(text)}"
        + (f' <a href="{e(guide["url"])}" target="_blank" rel="noopener noreferrer">Open {e(guide["console"])} \u2197</a>' if i == 0 and guide["url"] else "")
        + "</li>"
        for i, text in enumerate(guide["steps"])
    )
    cfg = json.dumps({"label": label, "origin": session.get("origin") or ""}).replace("<", "\\u003c")
    body = (
        f"<h1>Connect your {e(label)} account</h1>"
        f'<p class="who">For your account {e(mask_email(session["email"]))}</p>'
        f"<ol>{steps}</ol>"
        f'<form id="f" autocomplete="off">'
        f'<label for="key">Your {e(label)} API key</label>'
        f'<input id="key" type="password" spellcheck="false" placeholder="Paste your key" maxlength="400">'
        f'<label for="nick">Nickname (optional)</label>'
        f'<input id="nick" type="text" maxlength="{nickname_max}" placeholder="e.g. My work {e(label)}">'
        f'<p class="hint">Shown in the assistant instead of \u201c{e(label)}\u201d, e.g. \u201cMy work {e(label)} is thinking\u2026\u201d</p>'
        f'<div class="error" id="err" role="alert"></div>'
        f'<button id="go" type="submit">Connect</button></form>'
        f'<p class="privacy">You type your key here, on Penguin AI, not on the website. It\'s saved by Penguin AI, encrypted, '
        f"with your account's email, and used only to reach {e(label)} when you chat. Usage is billed to your {e(label)} account. "
        f"Disconnect in the assistant deletes the key and your email from Penguin AI.</p>"
        f'<script type="application/json" id="cfg">{cfg}</script><script nonce="{nonce}">{SCRIPT}</script>'
    )
    return head + body + "</div></main></body></html>", nonce


def same_origin(request_origin: str | None, own: list[str]) -> bool:
    """The page's own fetch sends Origin = this server; anything else is another site posting."""
    if not request_origin:
        return True  # no Origin (some same-origin requests): the secret token still protects it
    origin = request_origin.rstrip("/").lower()
    return any(origin == o.rstrip("/").lower() for o in own if o)


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"
