import asyncio
import copy

import pytest

from app import api_keys
from app.api_keys import FileKeyStore, MongoKeys, MongoKeyStore, create_key, read_keys, revoke_key
from app.assistant import Assistant
from tests.conftest import FakeLlama, post_json, run


class DuplicateKey(Exception):
    code = 11000


class FakeCursor:
    def __init__(self, docs):
        self.docs = docs

    async def to_list(self, _length=None):
        return self.docs


class FakeCollection:
    """Enough of a PyMongo async collection for the key store, including the unique active-nickname index."""

    def __init__(self):
        self.docs: dict = {}
        self.finds = 0
        self.down = False

    def _check_unique(self, doc):
        if not doc.get("nicknameLower"):
            return
        for other in self.docs.values():
            if other["_id"] != doc["_id"] and other.get("nicknameLower") == doc["nicknameLower"]:
                raise DuplicateKey("E11000 duplicate key")

    async def create_index(self, keys, **options):
        return options.get("name")

    def find(self, _filter=None, _projection=None):
        if self.down:
            raise ConnectionError("down")
        self.finds += 1
        return FakeCursor([copy.deepcopy(d) for d in self.docs.values()])

    async def insert_one(self, doc):
        if doc["_id"] in self.docs:
            raise DuplicateKey("E11000 duplicate key")
        self._check_unique(doc)
        self.docs[doc["_id"]] = copy.deepcopy(doc)

    async def update_one(self, flt, update):
        doc = self.docs.get(flt["_id"])
        if not doc:
            return
        updated = {**doc, **copy.deepcopy(update.get("$set", {}))}
        for k in update.get("$unset", {}):
            updated.pop(k, None)
        self._check_unique(updated)
        self.docs[flt["_id"]] = updated


def test_mongodb_keys_are_stored_hashed_with_a_nickname_and_found_by_it():
    col = FakeCollection()
    keys = MongoKeys(col)
    key, record = run(keys.create("Acme Farms", "acme-prod", 5))
    doc = col.docs[record["id"]]
    assert doc["nickname"] == "acme-prod" and doc["nicknameLower"] == "acme-prod"
    assert key.split("_")[2] not in repr(doc), "the secret is not stored"
    assert doc["createdAt"].year >= 2026, "a real date"
    listed = run(keys.list())
    assert [(k["id"], k["nickname"], k["name"], k["rateLimitPerMinute"]) for k in listed] == [(record["id"], "acme-prod", "Acme Farms", 5)]
    assert isinstance(listed[0]["createdAt"], str) and "nicknameLower" not in listed[0]


def test_mongodb_active_nicknames_are_unique_ignoring_case_and_free_again_once_revoked():
    keys = MongoKeys(FakeCollection())
    _, first = run(keys.create("Acme", "Acme"))
    with pytest.raises(ValueError, match="already used"):
        run(keys.create("Other", "acme"))
    assert run(keys.revoke("ACME"))["id"] == first["id"]
    _, second = run(keys.create("Acme again", "acme"))
    assert run(keys.revoke("acme"))["id"] == second["id"], "the active key wins"


def test_mongodb_rename_changes_checks_and_clears_nicknames():
    keys = MongoKeys(FakeCollection())
    _, a = run(keys.create("A", "alpha"))
    run(keys.create("B", "beta"))
    with pytest.raises(ValueError, match="already used"):
        run(keys.rename("alpha", "Beta"))
    assert run(keys.rename(a["id"], "alpha-2"))["nickname"] == "alpha-2"
    assert run(keys.revoke("alpha-2"))["id"] == a["id"]
    assert "nickname" not in run(keys.rename(a["id"], None))
    with pytest.raises(ValueError, match="No key with id or nickname"):
        run(keys.rename("nope", "x"))


def test_nicknames_must_be_short_and_plain_and_cant_look_like_an_id():
    keys = MongoKeys(FakeCollection())
    with pytest.raises(ValueError, match="look like a key id"):
        run(keys.create("A", "deadbeef"))
    with pytest.raises(ValueError, match="1-40 letters"):
        run(keys.create("A", "<script>"))
    with pytest.raises(ValueError, match="1-40 letters"):
        run(keys.create("A", "x" * 41))
    _, record = run(keys.create("A", "  "))
    assert "nickname" not in record, "blank means no nickname"


def test_mongodb_verify_checks_the_hash_caches_sees_new_keys_and_revokes_within_the_cache_time():
    async def scenario():
        col = FakeCollection()
        keys = MongoKeys(col)
        clock = [1000.0]
        store = MongoKeyStore(col, cache_seconds=30, now=lambda: clock[0])
        key, record = await keys.create("Acme")
        assert (await store.verify(key))["id"] == record["id"]
        assert await store.verify(key[:-1] + ("1" if key.endswith("0") else "0")) is None
        assert await store.verify("not-a-key") is None
        reads = col.finds
        await store.verify(key)
        assert col.finds == reads, "cached"

        clock[0] += 6
        fresh_key, fresh = await keys.create("New")
        assert await store.verify(fresh_key), "a new key works without waiting for the cache"

        await keys.revoke(record["id"])
        clock[0] += 31
        assert await store.verify(key) is None, "revoked after the cache time"
        await store.close()  # waits for the last-used updates
        assert col.docs[fresh["id"]]["lastUsedAt"] is not None, "last use is recorded"

    run(scenario())


def test_mongodb_verify_keeps_the_last_list_when_the_database_is_unreachable(capsys):
    async def scenario():
        col = FakeCollection()
        keys = MongoKeys(col)
        clock = [0.0]
        store = MongoKeyStore(col, cache_seconds=1, now=lambda: clock[0])
        key, _ = await keys.create("Acme")
        assert await store.verify(key)
        col.down = True
        clock[0] += 5
        assert await store.verify(key)
        cold = MongoKeyStore(col)
        with pytest.raises(ConnectionError):
            await cold.verify(key)  # no list yet: the server answers 503

    run(scenario())
    assert "using the last list" in capsys.readouterr().err


def test_mongodb_import_copies_keys_json_skipping_ones_already_there(tmp_path):
    file = tmp_path / "keys.json"
    key, record = create_key("Old", nickname="old", file=file)
    create_key("Gone", file=file)
    revoke_key(read_keys(file)[1]["id"], file)
    col = FakeCollection()
    keys = MongoKeys(col)
    assert run(keys.import_records(read_keys(file))) == (2, [])
    added, skipped = run(keys.import_records(read_keys(file)))
    assert (added, len(skipped)) == (0, 2)
    assert run(MongoKeyStore(col).verify(key))["id"] == record["id"], "imported keys keep working"


def test_node_written_documents_are_read_the_same():
    col = FakeCollection()
    from datetime import datetime

    secret = "a" * 48
    col.docs["ca5fe68f"] = {"_id": "ca5fe68f", "name": "From Node", "nickname": "node", "nicknameLower": "node",
                            "hash": api_keys.hash_secret(secret), "rateLimitPerMinute": 30,
                            "createdAt": datetime(2026, 12, 22, 9, 50, 16, 119000), "revokedAt": None, "lastUsedAt": None}
    record = run(MongoKeyStore(col).verify(f"bsk_ca5fe68f_{secret}"))
    assert record["createdAt"] == "2026-12-22T09:50:16.119Z"


def test_the_server_answers_503_not_401_when_keys_cant_be_checked(client_for, capsys):
    class Down:
        async def verify(self, _presented):
            raise ConnectionError("MongoDB down")

        async def close(self):
            pass

    client = client_for(token="internal", assistant=Assistant(FakeLlama({"content": "Hi"}, "fake")), model="fake", key_store=Down())
    headers = lambda t: {"Authorization": f"Bearer {t}"}
    assert client.get("/v1/providers", headers=headers("bsk_00000000_" + "0" * 48)).status_code == 503
    assert client.get("/v1/providers", headers=headers("internal")).status_code == 200, "the webapp's token doesn't need the database"


def test_mongodb_passwords_with_special_characters_work_as_pasted():
    from app.api_keys import normalize_mongodb_uri

    host = "@cluster0.abcde.mongodb.net/"
    assert normalize_mongodb_uri("mongodb+srv://user:pa@ss:w/rd#1" + host) == "mongodb+srv://user:pa%40ss%3Aw%2Frd%231" + host
    assert normalize_mongodb_uri("mongodb+srv://user:pa%40ss" + host) == "mongodb+srv://user:pa%40ss" + host, "already escaped stays the same"
    assert normalize_mongodb_uri("mongodb+srv://user:plain" + host + "?retryWrites=true") == "mongodb+srv://user:plain" + host + "?retryWrites=true"
    assert normalize_mongodb_uri("mongodb://localhost:27017/") == "mongodb://localhost:27017/"
