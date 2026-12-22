import json

import pytest

from app.api_keys import FileKeyStore, create_key
from app.assistant import Assistant
from app.errors import ProviderError
from app.main import Providers
from app.user_keys import Cipher, FileUserKeys, MongoUserKeys, clean_email
from tests.conftest import FakeLlama, run

SECRET = "test-secret-" + "x" * 40
VALID = "AIza-valid-user-key-1234"


class GeminiOnKey:
    """A Gemini that only works with VALID; remembers which keys it was called with."""

    used: list = []

    def __init__(self, key):
        self.key = key
        self.model = "gem-x"

    async def chat(self, messages, tools):
        GeminiOnKey.used.append(self.key)
        if self.key != VALID:
            raise ProviderError(401, "x")
        return {"content": "Hi from your Gemini"}

    async def verify(self):
        if self.key != VALID:
            raise ProviderError(401, "x")
        return True


def providers():
    llama = Assistant(FakeLlama({"content": "llama"}, "l"))

    async def verify_key(_id, key):
        return await GeminiOnKey(key).verify()

    return Providers(
        list=[{"id": "gemini", "label": "Gemini", "model": "gem-x", "needsKey": True}, {"id": "llama", "label": "Llama", "model": "l", "needsKey": False}],
        default_id="llama",
        assistant_for=lambda i: llama if i == "llama" else None,
        needs_key=lambda i: i == "gemini",
        assistant_with_key=lambda _i, key: Assistant(GeminiOnKey(key)),
        verify_key=verify_key,
    )


@pytest.fixture
def setup(tmp_path, client_for):
    keys_file = tmp_path / "keys.json"
    site_key, site = create_key("Acme Farms", file=keys_file)
    other_key, _ = create_key("Other Site", file=keys_file)
    store_file = tmp_path / "user_keys.json"
    store = FileUserKeys(Cipher(SECRET), store_file)
    client = client_for(token="t", providers=providers(), key_store=FileKeyStore(keys_file), user_keys=store)
    GeminiOnKey.used = []

    def call(method, path, body=None, user="ann@example.com", key=site_key):
        headers = {"Authorization": f"Bearer {key}", **({"X-Penguin-User": user} if user else {})}
        return client.request(method, path, content=json.dumps(body) if body is not None else None, headers=headers)

    return {"call": call, "file": store_file, "site": site, "other_key": other_key, "client": client}


def connect(setup, key=VALID, nickname="", user="ann@example.com", site_key=None):
    """What the widget does: the site asks for a link, the user types the key on Penguin AI's page."""
    kw = {"user": user, **({"key": site_key} if site_key else {})}
    link = setup["call"]("POST", "/v1/connect-sessions", {"provider": "gemini", "origin": "https://acme.test"}, **kw)
    assert link.status_code == 200, link.text
    path = "/" + link.json()["url"].split("/", 3)[3]
    return setup["client"].post(path, json={"apiKey": key, "nickname": nickname}, headers={"Origin": "http://testserver"})


def connect(setup, key=VALID, nickname="", user="ann@example.com", site_key=None):
    """What the widget does: the site asks for a link, the user types the key on Penguin AI's page."""
    kw = {"user": user, **({"key": site_key} if site_key else {})}
    link = setup["call"]("POST", "/v1/connect-sessions", {"provider": "gemini", "origin": "https://acme.test"}, **kw)
    assert link.status_code == 200, link.text
    path = "/" + link.json()["url"].split("/", 3)[3]
    return setup["client"].post(path, json={"apiKey": key, "nickname": nickname}, headers={"Origin": "http://testserver"})


def chat(call, **kw):
    return call("POST", "/v1/assist", {"provider": "gemini", "messages": [{"role": "user", "content": "hi"}], "context": {}}, **kw)


def test_connect_saves_the_key_encrypted_and_chat_uses_it_without_the_browser(setup, capsys):
    call = setup["call"]
    listed = call("GET", "/v1/providers").json()
    assert listed["storesKeys"] is True
    assert listed["providers"][0] == {"id": "gemini", "label": "Gemini", "needsKey": True, "connected": False}

    saved = connect(setup)
    assert (saved.status_code, saved.json()) == (200, {"ok": True, "provider": "gemini", "last4": "1234", "nickname": ""})

    stored = setup["file"].read_text()
    assert VALID not in stored, "the key is encrypted at rest"
    record = json.loads(stored)["records"][0]
    assert (record["email"], record["provider"], record["siteId"], record["last4"]) == ("ann@example.com", "gemini", setup["site"]["id"], "1234")
    assert (setup["file"].stat().st_mode & 0o777) == 0o600

    listed = call("GET", "/v1/providers").json()["providers"][0]
    assert (listed["connected"], listed["keyHint"]) == (True, "1234")

    reply = chat(call)
    assert (reply.status_code, reply.json()["reply"]) == (200, "Hi from your Gemini")
    assert GeminiOnKey.used == [VALID]
    assert json.loads(setup["file"].read_text())["records"][0]["lastUsedAt"]
    logs = capsys.readouterr()
    assert VALID not in logs.out + logs.err


def test_disconnect_deletes_the_key_and_the_email(setup):
    call = setup["call"]
    connect(setup)
    connect(setup, user="bob@example.com")
    gone = call("DELETE", "/v1/credentials", {"provider": "gemini"})
    assert gone.json() == {"ok": True, "deleted": 1}
    stored = setup["file"].read_text()
    assert "ann@example.com" not in stored, "the user's email is gone with the key"
    assert "bob@example.com" in stored, "other users keep theirs"
    assert call("GET", "/v1/providers").json()["providers"][0]["connected"] is False
    assert chat(call).json()["code"] == "provider_key_required"
    assert call("DELETE", "/v1/credentials", {}, user="bob@example.com").json() == {"ok": True, "deleted": 1}, "no provider: all of theirs"
    assert json.loads(setup["file"].read_text())["records"] == []


def test_keys_are_kept_apart_per_user_and_per_site(setup):
    call = setup["call"]
    connect(setup)
    assert chat(call, user="mallory@example.com").json()["code"] == "provider_key_required", "another user can't use Ann's key"
    assert chat(call, key=setup["other_key"]).json()["code"] == "provider_key_required", "another site can't use it either"
    assert chat(call, user=None).json()["code"] == "provider_key_required"


def test_a_key_that_doesnt_work_isnt_saved(setup):
    call = setup["call"]
    bad = connect(setup, key="wrong-key-123456")
    assert (bad.status_code, bad.json()["code"]) == (400, "provider_key_invalid")
    assert not setup["file"].exists() or "records" not in setup["file"].read_text() or json.loads(setup["file"].read_text())["records"] == []


def test_the_user_must_be_named_and_must_be_an_email(setup):
    call = setup["call"]
    assert call("POST", "/v1/connect-sessions", {"provider": "gemini"}, user=None).json()["code"] == "user_required"
    assert call("GET", "/v1/providers", user="not an email").json()["code"] == "user_invalid"
    assert call("POST", "/v1/connect-sessions", {"provider": "llama"}).status_code == 400
    assert clean_email(" Ann@Example.COM ") == "ann@example.com"


def test_a_saved_key_that_stops_working_says_to_reconnect(setup, tmp_path):
    call = setup["call"]
    connect(setup)
    # The user revoked the key at Google: simulate by storing a different (now invalid) one
    run(FileUserKeys(Cipher(SECRET), setup["file"]).save(setup["site"]["id"], "ann@example.com", "gemini", "revoked-key-9999"))
    res = chat(call)
    assert (res.status_code, res.json()["code"]) == (400, "provider_key_invalid")
    assert "Disconnect Gemini and connect again" in res.json()["error"]


def test_a_browser_sent_key_still_works_for_sites_that_dont_name_the_user(setup):
    res = setup["call"]("POST", "/v1/assist", {"provider": "gemini", "credentials": {"apiKey": VALID}, "messages": [{"role": "user", "content": "hi"}], "context": {}}, user=None)
    assert res.json()["reply"] == "Hi from your Gemini"


def test_a_record_cant_be_moved_to_another_user_or_read_with_another_secret(tmp_path):
    file = tmp_path / "u.json"
    store = FileUserKeys(Cipher(SECRET), file)
    run(store.save("site1", "ann@example.com", "gemini", VALID))
    data = json.loads(file.read_text())
    data["records"][0].update({"_id": "site1/gemini/eve@example.com", "email": "eve@example.com"})
    file.write_text(json.dumps(data))
    assert run(store.get("site1", "eve@example.com", "gemini")) is None, "the email is bound into the encryption"
    run(FileUserKeys(Cipher(SECRET), file).delete("site1", "eve@example.com"))
    run(store.save("site1", "ann@example.com", "gemini", VALID))
    assert run(FileUserKeys(Cipher("another-secret-" + "y" * 40), file).get("site1", "ann@example.com", "gemini")) is None
    with pytest.raises(ValueError, match="at least 32"):
        Cipher("short")


class FakeUserCollection:
    def __init__(self):
        self.docs = {}

    async def find_one(self, flt, projection=None):
        return self.docs.get(flt["_id"])

    async def replace_one(self, flt, doc, upsert=False):
        self.docs[flt["_id"]] = dict(doc)

    async def update_one(self, flt, update):
        if flt["_id"] in self.docs:
            self.docs[flt["_id"]].update(update["$set"])

    def find(self, flt, projection=None):
        docs = [d for d in self.docs.values() if all(d.get(k) == v for k, v in flt.items())]

        class Cursor:
            async def to_list(self, _n=None):
                return docs

        return Cursor()

    async def delete_many(self, flt):
        gone = [i for i, d in self.docs.items() if all(d.get(k) == v for k, v in flt.items())]
        for i in gone:
            del self.docs[i]

        class Result:
            deleted_count = len(gone)

        return Result()


def test_mongodb_records_hold_email_and_encrypted_key_and_delete_removes_both():
    col = FakeUserCollection()
    store = MongoUserKeys(Cipher(SECRET), col)
    assert run(store.save("s1", "ann@example.com", "claude", "sk-ant-abcd-WXYZ")) == {"provider": "claude", "last4": "WXYZ", "nickname": ""}
    doc = col.docs["s1/claude/ann@example.com"]
    assert doc["email"] == "ann@example.com" and "sk-ant" not in json.dumps(doc["key"])
    assert run(store.get("s1", "ann@example.com", "claude")) == "sk-ant-abcd-WXYZ"
    assert run(store.connected("s1", "ann@example.com")) == {"claude": {"last4": "WXYZ", "nickname": ""}}
    assert run(store.delete("s1", "ann@example.com", "claude")) == 1
    assert col.docs == {}


def test_users_can_nickname_their_ai_and_rename_it(setup):
    call = setup["call"]
    saved = connect(setup, nickname="  My work\nGemini  ")
    assert saved.json()["nickname"] == "My work Gemini"
    listed = call("GET", "/v1/providers").json()["providers"][0]
    assert (listed["nickname"], listed["label"]) == ("My work Gemini", "Gemini")
    renamed = call("PATCH", "/v1/credentials", {"provider": "gemini", "nickname": "x" * 60})
    assert renamed.json()["nickname"] == "x" * 40, "nicknames are capped at 40 characters"
    assert call("PATCH", "/v1/credentials", {"provider": "gemini", "nickname": ""}).json()["nickname"] == ""
    assert "nickname" not in call("GET", "/v1/providers").json()["providers"][0], "empty: the AI's own name again"
    assert call("PATCH", "/v1/credentials", {"provider": "gemini", "nickname": "Hi"}, user="bob@example.com").status_code == 404


def test_the_key_is_typed_on_penguins_page_not_sent_by_the_website(setup):
    call = setup["call"]
    # A website's server can no longer hand Penguin AI a user's key
    sent = call("POST", "/v1/credentials", {"provider": "gemini", "credentials": {"apiKey": VALID}})
    assert (sent.status_code, sent.json()["code"]) == (400, "use_connect_page")
    assert not setup["file"].exists() or json.loads(setup["file"].read_text())["records"] == []

    link = call("POST", "/v1/connect-sessions", {"provider": "gemini", "origin": "https://acme.test/"}).json()
    assert link["url"].startswith("http://testserver/connect/")
    path = "/" + link["url"].split("/", 3)[3]
    page = setup["client"].get(path)
    assert page.status_code == 200
    assert "Connect your Gemini account" in page.text and "an***@example.com" in page.text, "the email comes from the session"
    assert "ann@example.com" not in page.text
    csp = page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "connect-src 'self'" in csp
    assert page.headers["referrer-policy"] == "no-referrer" and page.headers["cache-control"] == "no-store"
    assert '"origin": "https://acme.test"' in page.text, "the connected message only goes to the website that asked"

    # Another site can't post a key into the link
    other = setup["client"].post(path, json={"apiKey": VALID}, headers={"Origin": "https://evil.test"})
    assert other.status_code == 403

    ok = setup["client"].post(path, json={"apiKey": VALID, "nickname": "Work"}, headers={"Origin": "http://testserver"})
    assert ok.json() == {"ok": True, "provider": "gemini", "last4": "1234", "nickname": "Work"}
    record = json.loads(setup["file"].read_text())["records"][0]
    assert (record["email"], record["siteId"]) == ("ann@example.com", setup["site"]["id"])

    # One use only
    again = setup["client"].post(path, json={"apiKey": VALID}, headers={"Origin": "http://testserver"})
    assert (again.status_code, again.json()["expired"]) == (410, True)
    assert setup["client"].get(path).status_code == 410


def test_a_connect_link_stops_after_five_wrong_keys_and_expires(setup):
    from app.connect_page import ConnectSessions

    call = setup["call"]
    path = "/" + call("POST", "/v1/connect-sessions", {"provider": "gemini"}).json()["url"].split("/", 3)[3]
    for _ in range(4):
        assert setup["client"].post(path, json={"apiKey": "wrong-1"}).json()["code"] == "provider_key_invalid"
    fifth = setup["client"].post(path, json={"apiKey": "wrong-1"})
    assert (fifth.status_code, fifth.json()["expired"]) == (410, True)
    assert setup["client"].post(path, json={"apiKey": VALID}).status_code == 410

    clock = [1000.0]
    sessions = ConnectSessions(now=lambda: clock[0])
    token, _ = sessions.create("s", "a@b.co", "gemini", None)
    assert sessions.get(token)
    clock[0] += 15 * 60 + 1
    assert sessions.get(token) is None
    assert sessions.get("x" * 200) is None
