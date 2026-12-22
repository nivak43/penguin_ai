"""Users' own AI keys (Gemini, Claude, ChatGPT), saved when they press Connect in the widget and
deleted when they press Disconnect.

Each record belongs to one site (the customer API key it came through, or "internal" for the
webapp token), one user email (sent by that site's server, never by the browser) and one AI.
The key is encrypted with AES-256-GCM using KEY_ENCRYPTION_SECRET, which lives only in the
environment, never in the database; the site, email and AI are bound into the encryption, so a
record can't be moved to another user. Disconnecting deletes the whole record: the key and the
email. Only the last 4 characters are kept in clear, to show "connected (…x9Qz)", plus the
nickname the user gave this AI ("My work Gemini"), which the widget shows instead of the AI's name.

Where records live: the userKeys collection of MONGODB_DB when MONGODB_URI is set, otherwise
USER_KEYS_FILE (default ai-services/user_keys.json, never committed)."""
import base64
import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .api_keys import normalize_mongodb_uri, now_iso, to_datetime, to_iso
from .env import ROOT, log

COLLECTION = "userKeys"
EMAIL_PATTERN = re.compile(r"^[^\s@<>()\[\],;:\"]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")
MIN_SECRET_CHARS = 32


def clean_email(value: Any) -> str | None:
    """The user's email, lower-cased, or None when it isn't a plain email address."""
    email = str(value or "").strip().lower()
    return email if len(email) <= 254 and EMAIL_PATTERN.match(email) else None


NICKNAME_MAX = 40


def clean_nickname(value: Any) -> str:
    """What the user calls this AI ("My work Gemini"): one line, no control characters, 40 at most.
    Empty means none (the AI's own name is shown)."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()[:NICKNAME_MAX]


def record_id(site: str, email: str, provider: str) -> str:
    return f"{site}/{provider}/{email}"


class Cipher:
    def __init__(self, secret: str):
        if len(secret or "") < MIN_SECRET_CHARS:
            raise ValueError(f"KEY_ENCRYPTION_SECRET must be at least {MIN_SECRET_CHARS} characters")
        self._aead = AESGCM(hashlib.sha256(secret.encode()).digest())

    @staticmethod
    def _bound(site: str, email: str, provider: str) -> bytes:
        return f"penguin-user-key\n{site}\n{email}\n{provider}".encode()

    def seal(self, plaintext: str, site: str, email: str, provider: str) -> dict:
        nonce = secrets.token_bytes(12)
        data = self._aead.encrypt(nonce, plaintext.encode(), self._bound(site, email, provider))
        return {"alg": "AES-256-GCM", "nonce": base64.b64encode(nonce).decode(), "data": base64.b64encode(data).decode()}

    def open(self, sealed: dict, site: str, email: str, provider: str) -> str:
        return self._aead.decrypt(base64.b64decode(sealed["nonce"]), base64.b64decode(sealed["data"]), self._bound(site, email, provider)).decode()


def new_doc(cipher: Cipher, site: str, email: str, provider: str, key: str, previous: dict | None, nickname: str = "") -> dict:
    now = now_iso()
    return {
        "_id": record_id(site, email, provider),
        "siteId": site,
        "email": email,
        "provider": provider,
        "key": cipher.seal(key, site, email, provider),
        "last4": key[-4:],
        "nickname": clean_nickname(nickname),
        "createdAt": (previous or {}).get("createdAt") or now,
        "updatedAt": now,
        "lastUsedAt": None,
    }


def summary(doc: dict) -> dict:
    return {"last4": doc["last4"], "nickname": doc.get("nickname") or ""}


class _Base:
    def __init__(self, cipher: Cipher):
        self.cipher = cipher

    def _open(self, doc: dict | None) -> str | None:
        if not doc:
            return None
        try:
            return self.cipher.open(doc["key"], doc["siteId"], doc["email"], doc["provider"])
        except Exception:  # noqa: BLE001 - a changed KEY_ENCRYPTION_SECRET or a damaged record
            log(f"Couldn't decrypt the saved {doc.get('provider')} key of a user: ask them to connect again")
            return None


class FileUserKeys(_Base):
    kind = "file"

    def __init__(self, cipher: Cipher, file: Path | str | None = None):
        super().__init__(cipher)
        self.file = Path(file or os.environ.get("USER_KEYS_FILE") or ROOT / "user_keys.json")

    def _read(self) -> dict:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return {d["_id"]: d for d in data.get("records", [])} if isinstance(data, dict) else {}

    def _write(self, docs: dict) -> None:
        tmp = self.file.with_name(self.file.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps({"records": list(docs.values())}, indent=2) + "\n")
        os.replace(tmp, self.file)

    async def save(self, site: str, email: str, provider: str, key: str, nickname: str = "") -> dict:
        docs = self._read()
        doc = new_doc(self.cipher, site, email, provider, key, docs.get(record_id(site, email, provider)), nickname)
        docs[doc["_id"]] = doc
        self._write(docs)
        return {"provider": provider, **summary(doc)}

    async def rename(self, site: str, email: str, provider: str, nickname: str) -> dict | None:
        docs = self._read()
        doc = docs.get(record_id(site, email, provider))
        if not doc:
            return None
        doc.update(nickname=clean_nickname(nickname), updatedAt=now_iso())
        self._write(docs)
        return {"provider": provider, **summary(doc)}

    async def get(self, site: str, email: str, provider: str) -> str | None:
        docs = self._read()
        doc = docs.get(record_id(site, email, provider))
        key = self._open(doc)
        if key:
            doc["lastUsedAt"] = now_iso()
            self._write(docs)
        return key

    async def connected(self, site: str, email: str) -> dict:
        return {d["provider"]: summary(d) for d in self._read().values() if d["siteId"] == site and d["email"] == email}

    async def delete(self, site: str, email: str, provider: str | None = None) -> int:
        docs = self._read()
        gone = [i for i, d in docs.items() if d["siteId"] == site and d["email"] == email and (provider is None or d["provider"] == provider)]
        for i in gone:
            del docs[i]
        if gone:
            self._write(docs)
        return len(gone)

    async def close(self) -> None:
        pass


class MongoUserKeys(_Base):
    kind = "mongodb"

    def __init__(self, cipher: Cipher, collection: Any, close=None):
        super().__init__(cipher)
        self.collection = collection
        self._close = close

    @staticmethod
    def _to_db(doc: dict) -> dict:
        return {**doc, **{f: to_datetime(doc[f]) for f in ("createdAt", "updatedAt", "lastUsedAt")}}

    async def save(self, site: str, email: str, provider: str, key: str, nickname: str = "") -> dict:
        previous = await self.collection.find_one({"_id": record_id(site, email, provider)}, {"createdAt": 1})
        if previous:
            previous = {"createdAt": to_iso(previous.get("createdAt"))}
        doc = new_doc(self.cipher, site, email, provider, key, previous, nickname)
        await self.collection.replace_one({"_id": doc["_id"]}, self._to_db(doc), upsert=True)
        return {"provider": provider, **summary(doc)}

    async def rename(self, site: str, email: str, provider: str, nickname: str) -> dict | None:
        _id = record_id(site, email, provider)
        doc = await self.collection.find_one({"_id": _id}, {"last4": 1})
        if not doc:
            return None
        name = clean_nickname(nickname)
        await self.collection.update_one({"_id": _id}, {"$set": {"nickname": name, "updatedAt": datetime.now(timezone.utc)}})
        return {"provider": provider, "last4": doc["last4"], "nickname": name}

    async def get(self, site: str, email: str, provider: str) -> str | None:
        doc = await self.collection.find_one({"_id": record_id(site, email, provider)})
        key = self._open(doc)
        if key:
            await self.collection.update_one({"_id": doc["_id"]}, {"$set": {"lastUsedAt": datetime.now(timezone.utc)}})
        return key

    async def connected(self, site: str, email: str) -> dict:
        docs = await self.collection.find({"siteId": site, "email": email}, {"provider": 1, "last4": 1, "nickname": 1}).to_list(None)
        return {d["provider"]: summary(d) for d in docs}

    async def delete(self, site: str, email: str, provider: str | None = None) -> int:
        query = {"siteId": site, "email": email, **({"provider": provider} if provider else {})}
        result = await self.collection.delete_many(query)
        return int(getattr(result, "deleted_count", 0))

    async def close(self) -> None:
        if self._close:
            await self._close()


def open_user_keys(env: Mapping[str, str] = os.environ):
    """None when KEY_ENCRYPTION_SECRET isn't set: then keys stay in the visitor's browser, as before."""
    secret = env.get("KEY_ENCRYPTION_SECRET") or ""
    if not secret:
        return None
    cipher = Cipher(secret)
    if not env.get("MONGODB_URI"):
        return FileUserKeys(cipher, env.get("USER_KEYS_FILE") or None)
    from pymongo import AsyncMongoClient

    client = AsyncMongoClient(normalize_mongodb_uri(env["MONGODB_URI"]), serverSelectionTimeoutMS=10000, appname="penguin-ai-services")
    return MongoUserKeys(cipher, client[env.get("MONGODB_DB") or "penguin_ai"][COLLECTION], close=client.close)
