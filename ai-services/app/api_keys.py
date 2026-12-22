"""API keys for other websites using the assistant through the @penguinai/ai-assistant package.

Keys look like bsk_<id>_<secret>. Only a SHA-256 hash of the secret is stored, never the key.
Each key has a name (who it is for) and an optional nickname: a short handle such as "acme-prod"
that list, revoke and rename accept in place of the id. A nickname is unique among active keys,
ignoring case, and is free to reuse once its key is revoked.

Where keys live:
  MONGODB_URI set: the apiKeys collection of MONGODB_DB (default penguin_ai), e.g. MongoDB Atlas
  otherwise:       KEYS_FILE (default ai-services/keys.json, never committed)
Revoking applies without a restart: within KEY_CACHE_SECONDS (default 30) on MongoDB, at once with
the file. The formats are the same as the Node version of this service used."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from .env import ROOT, log

KEY_PATTERN = re.compile(r"^bsk_([a-f0-9]{8})_([a-f0-9]{48})$")
ID_PATTERN = re.compile(r"^[a-f0-9]{8}$")
NICKNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")
COLLECTION = "apiKeys"


def default_file() -> Path:
    return Path(os.environ.get("KEYS_FILE") or ROOT / "keys.json")


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def now_iso() -> str:
    """The same ISO form the Node service wrote: 2026-12-22T09:50:16.119Z."""
    return to_iso(datetime.now(timezone.utc))


def to_iso(value: Any) -> str | None:
    if not value:
        return None
    if isinstance(value, str):
        return value
    if value.tzinfo is None:  # PyMongo returns naive UTC datetimes
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def to_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def clean_nickname(nickname: Any) -> str | None:
    """The cleaned nickname, or None for none; raises ValueError when it isn't allowed."""
    if nickname is None or str(nickname).strip() == "":
        return None
    value = str(nickname).strip()
    if ID_PATTERN.match(value):
        raise ValueError("A nickname can't look like a key id (8 hex characters)")
    if not NICKNAME_PATTERN.match(value):
        raise ValueError("A nickname is 1-40 letters, digits, spaces, dots, dashes or underscores, starting with a letter or digit")
    return value


def new_record(name: Any, nickname: Any, rate_limit_per_minute: Any, taken_ids: set) -> tuple[str, dict]:
    if not name or not str(name).strip():
        raise ValueError("A name is required (who the key is for)")
    while True:
        key_id = secrets.token_hex(4)
        if key_id not in taken_ids:
            break
    secret = secrets.token_hex(24)
    try:
        rate = int(float(rate_limit_per_minute)) if rate_limit_per_minute not in (None, "") else 30
    except (TypeError, ValueError):
        rate = 30
    record = {
        "id": key_id,
        "name": str(name).strip(),
        "hash": hash_secret(secret),
        "rateLimitPerMinute": rate or 30,
        "createdAt": now_iso(),
        "revokedAt": None,
        "lastUsedAt": None,
    }
    nick = clean_nickname(nickname)
    if nick:
        record["nickname"] = nick
    return f"bsk_{key_id}_{secret}", record


def nickname_taken(records: list, nickname: str | None, except_id: str | None = None) -> bool:
    if not nickname:
        return False
    lower = nickname.lower()
    return any(not r.get("revokedAt") and r["id"] != except_id and r.get("nickname") and r["nickname"].lower() == lower for r in records)


def taken_message(nickname: str) -> str:
    return f'The nickname "{nickname}" is already used by an active key'


def find_record(records: list, ref: Any) -> dict:
    """A key by id or nickname; an active key wins over revoked ones with the same nickname."""
    wanted = str(ref or "").strip()
    if not wanted:
        raise ValueError("Give a key id or nickname")
    for record in records:
        if record["id"] == wanted:
            return record
    lower = wanted.lower()
    named = [r for r in records if r.get("nickname") and r["nickname"].lower() == lower]
    active = [r for r in named if not r.get("revokedAt")]
    if active:
        return active[0]
    if named:
        return named[-1]
    raise ValueError(f'No key with id or nickname "{wanted}"')


def matches(record: dict | None, secret: str) -> bool:
    if not record or record.get("revokedAt"):
        return False
    return hmac.compare_digest(record["hash"], hash_secret(secret))


# ---------------------------------------------------------------- keys.json


def read_keys(file: Path | str | None = None) -> list:
    path = Path(file) if file else default_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    keys = data.get("keys") if isinstance(data, dict) else None
    return keys if isinstance(keys, list) else []


def write_keys(keys: list, file: Path | str | None = None) -> None:
    path = Path(file) if file else default_file()
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(json.dumps({"keys": keys}, indent=2) + "\n")
    os.replace(tmp, path)


def create_key(name: Any, nickname: Any = None, rate_limit_per_minute: Any = 30, file: Path | str | None = None) -> tuple[str, dict]:
    """Returns (key, record); the key is shown once and never stored."""
    keys = read_keys(file)
    key, record = new_record(name, nickname, rate_limit_per_minute, {k["id"] for k in keys})
    if nickname_taken(keys, record.get("nickname")):
        raise ValueError(taken_message(record["nickname"]))
    write_keys([*keys, record], file)
    return key, record


def revoke_key(ref: Any, file: Path | str | None = None) -> dict:
    keys = read_keys(file)
    record = find_record(keys, ref)
    record["revokedAt"] = record.get("revokedAt") or now_iso()
    write_keys(keys, file)
    return record


def rename_key(ref: Any, nickname: Any, file: Path | str | None = None) -> dict:
    keys = read_keys(file)
    record = find_record(keys, ref)
    nick = clean_nickname(nickname)
    if nickname_taken(keys, nick, record["id"]):
        raise ValueError(taken_message(nick))
    if nick:
        record["nickname"] = nick
    else:
        record.pop("nickname", None)
    write_keys(keys, file)
    return record


class FileKeyStore:
    """Checks presented keys against the file, re-reading it only when it changes."""

    kind = "file"

    def __init__(self, file: Path | str | None = None):
        self.file = Path(file) if file else default_file()
        self._mtime: int = -1
        self._keys: list = []

    def _current(self) -> list:
        try:
            mtime = self.file.stat().st_mtime_ns
        except OSError:
            mtime = 0
        if mtime != self._mtime:
            self._mtime, self._keys = mtime, (read_keys(self.file) if mtime else [])
        return self._keys

    async def verify(self, presented: Any) -> dict | None:
        """The active key record for a presented key, or None."""
        match = KEY_PATTERN.match(str(presented or ""))
        if not match:
            return None
        record = next((k for k in self._current() if k["id"] == match.group(1)), None)
        return record if matches(record, match.group(2)) else None

    async def close(self) -> None:
        pass


class FileKeys:
    """The keys.json commands, as coroutines, so the CLI treats both stores alike."""

    kind = "file"

    def __init__(self, file: Path | str | None = None):
        self.file = Path(file) if file else default_file()
        self.where = str(self.file)

    async def create(self, name, nickname=None, rate_limit_per_minute=30):
        return create_key(name, nickname, rate_limit_per_minute, self.file)

    async def list(self):
        return read_keys(self.file)

    async def revoke(self, ref):
        return revoke_key(ref, self.file)

    async def rename(self, ref, nickname):
        return rename_key(ref, nickname, self.file)

    async def close(self):
        pass


# ---------------------------------------------------------------- MongoDB
# Documents use the key id as _id and real dates; nicknameLower exists only on active keys with a
# nickname, so a unique index on it keeps active nicknames unique and lets revoked ones be reused.


def to_doc(record: dict) -> dict:
    doc = {"_id": record["id"], **{k: v for k, v in record.items() if k != "id"}}
    doc["createdAt"] = to_datetime(record.get("createdAt"))
    doc["revokedAt"] = to_datetime(record.get("revokedAt"))
    doc["lastUsedAt"] = to_datetime(record.get("lastUsedAt"))
    if record.get("nickname") and not record.get("revokedAt"):
        doc["nicknameLower"] = record["nickname"].lower()
    return doc


def from_doc(doc: dict) -> dict:
    record = {"id": doc["_id"], **{k: v for k, v in doc.items() if k not in ("_id", "nicknameLower")}}
    for field in ("createdAt", "revokedAt", "lastUsedAt"):
        record[field] = to_iso(doc.get(field))
    return record


def is_duplicate(err: Exception) -> bool:
    return getattr(err, "code", None) in (11000, 11001)


class MongoKeys:
    """The key commands on a MongoDB collection (or anything with the same few async methods)."""

    kind = "mongodb"

    def __init__(self, collection: Any, close: Callable | None = None, where: str = COLLECTION):
        self.collection = collection
        self._close = close
        self.where = where
        self._indexed = False

    async def _ready(self) -> None:
        if not self._indexed:
            await self.collection.create_index(
                [("nicknameLower", 1)], unique=True, partialFilterExpression={"nicknameLower": {"$exists": True}}, name="active_nickname_unique"
            )
            self._indexed = True

    async def list(self) -> list:
        return [from_doc(d) for d in await self.collection.find({}).to_list(None)]

    async def create(self, name, nickname=None, rate_limit_per_minute=30):
        await self._ready()
        records = await self.list()
        key, record = new_record(name, nickname, rate_limit_per_minute, {r["id"] for r in records})
        if nickname_taken(records, record.get("nickname")):
            raise ValueError(taken_message(record["nickname"]))
        try:
            await self.collection.insert_one(to_doc(record))
        except Exception as err:
            if is_duplicate(err):
                raise ValueError(taken_message(record.get("nickname") or "")) from err
            raise
        return key, record

    async def revoke(self, ref):
        record = find_record(await self.list(), ref)
        if not record.get("revokedAt"):
            record["revokedAt"] = now_iso()
            await self.collection.update_one(
                {"_id": record["id"]}, {"$set": {"revokedAt": to_datetime(record["revokedAt"])}, "$unset": {"nicknameLower": ""}}
            )
        return record

    async def rename(self, ref, nickname):
        await self._ready()
        records = await self.list()
        record = find_record(records, ref)
        nick = clean_nickname(nickname)
        if nickname_taken(records, nick, record["id"]):
            raise ValueError(taken_message(nick))
        if nick:
            update = {"$set": {"nickname": nick, **({} if record.get("revokedAt") else {"nicknameLower": nick.lower()})}}
        else:
            update = {"$unset": {"nickname": "", "nicknameLower": ""}}
        try:
            await self.collection.update_one({"_id": record["id"]}, update)
        except Exception as err:
            if is_duplicate(err):
                raise ValueError(taken_message(nick or "")) from err
            raise
        if nick:
            record["nickname"] = nick
        else:
            record.pop("nickname", None)
        return record

    async def import_records(self, records: list) -> tuple[int, list]:
        """Copies keys from keys.json that aren't in MongoDB yet; returns (added, skipped)."""
        await self._ready()
        existing = await self.list()
        ids = {r["id"] for r in existing}
        added, skipped = 0, []
        for record in records:
            if record["id"] in ids:
                skipped.append(f"{record['id']} (already there)")
                continue
            copy = {"lastUsedAt": None, **record}
            if copy.get("nickname") and not copy.get("revokedAt") and nickname_taken(existing, copy["nickname"]):
                skipped.append(f'{record["id"]} (nickname "{copy["nickname"]}" is taken)')
                continue
            await self.collection.insert_one(to_doc(copy))
            existing.append(copy)
            ids.add(copy["id"])
            added += 1
        return added, skipped

    async def close(self):
        if self._close:
            await self._close()


class MongoKeyStore:
    """Checks presented keys against MongoDB. Keys are kept in memory and re-read every
    cache_seconds, and at most every 5 s when a key id isn't known (so a new key works right away
    without random ids flooding the database). If MongoDB can't be reached, the last list read
    keeps working."""

    kind = "mongodb"

    def __init__(self, collection: Any, cache_seconds: float = 30, close: Callable | None = None, now: Callable[[], float] = time.monotonic):
        self.collection = collection
        self.cache_seconds = cache_seconds
        self._close = close
        self._now = now
        self._records: dict | None = None
        self._loaded_at = 0.0
        self._last_miss_load = float("-inf")
        self._loading: asyncio.Future | None = None
        self._last_touched: dict[str, float] = {}
        self._tasks: set = set()

    async def _load(self) -> None:
        docs = await self.collection.find({}, {"nicknameLower": 0}).to_list(None)
        self._records = {d["_id"]: from_doc(d) for d in docs}
        self._loaded_at = self._now()

    async def _refresh(self) -> None:
        if self._loading is None:
            self._loading = asyncio.ensure_future(self._load())
        loading = self._loading
        try:
            await asyncio.shield(loading)
        except Exception as err:
            if self._records is None:
                raise
            log("Couldn't re-read API keys from MongoDB, using the last list:", err)
        finally:
            if self._loading is loading and loading.done():
                self._loading = None

    def _touch(self, key_id: str) -> None:
        """Records when a key was last used, at most once a minute per key; never delays the request."""
        t = self._now()
        if t - self._last_touched.get(key_id, float("-inf")) < 60:
            return
        self._last_touched[key_id] = t

        async def update():
            try:
                await self.collection.update_one({"_id": key_id}, {"$set": {"lastUsedAt": datetime.now(timezone.utc)}})
            except Exception as err:  # noqa: BLE001 - logged, never fails the request
                log("Couldn't record API key use:", err)

        task = asyncio.ensure_future(update())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def verify(self, presented: Any) -> dict | None:
        """The active key record for a presented key, or None."""
        match = KEY_PATTERN.match(str(presented or ""))
        if not match:
            return None
        key_id, secret = match.group(1), match.group(2)
        if self._records is None or self._now() - self._loaded_at > self.cache_seconds:
            await self._refresh()
        if key_id not in self._records and self._now() - self._last_miss_load > 5:
            self._last_miss_load = self._now()
            await self._refresh()
        record = self._records.get(key_id)
        if not matches(record, secret):
            return None
        self._touch(key_id)
        return record

    async def close(self):
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._close:
            await self._close()


def normalize_mongodb_uri(uri: str) -> str:
    """Escapes the user name and password, so a password with @, :, / or # works as pasted from
    Atlas. Host names never contain @, so the last @ before the hosts ends the password."""
    from urllib.parse import quote_plus, unquote_plus

    match = re.match(r"^(mongodb(?:\+srv)?://)(.*)$", uri, re.S)
    if not match or "@" not in match.group(2):
        return uri
    scheme, rest_of_uri = match.groups()
    userinfo, _, after = rest_of_uri.rpartition("@")
    hosts, rest = re.match(r"^([^/?]*)(.*)$", after, re.S).groups()
    user, sep, password = userinfo.partition(":")
    escaped = quote_plus(unquote_plus(user)) + (sep + quote_plus(unquote_plus(password)) if sep else "")
    return f"{scheme}{escaped}@{hosts}{rest}"


def _mongo_collection(env: Mapping[str, str]):
    from pymongo import AsyncMongoClient

    client = AsyncMongoClient(normalize_mongodb_uri(env["MONGODB_URI"]), serverSelectionTimeoutMS=10000, appname="penguin-ai-services")
    db = env.get("MONGODB_DB") or "penguin_ai"
    return client[db][COLLECTION], client.close, f"{db}.{COLLECTION}"


def open_keys(env: Mapping[str, str] = os.environ):
    """For the CLI: MongoDB when MONGODB_URI is set, otherwise keys.json."""
    if not env.get("MONGODB_URI"):
        return FileKeys(env.get("KEYS_FILE") or None)
    collection, close, where = _mongo_collection(env)
    return MongoKeys(collection, close=close, where=where)


def open_key_store(env: Mapping[str, str] = os.environ):
    """For the server: the same choice. PyMongo connects on the first key check."""
    if not env.get("MONGODB_URI"):
        return FileKeyStore(env.get("KEYS_FILE") or None)
    collection, close, _ = _mongo_collection(env)
    return MongoKeyStore(collection, cache_seconds=float(env.get("KEY_CACHE_SECONDS") or 30), close=close)
