import json
import os
import time

from app.api_keys import FileKeyStore, create_key, read_keys, rename_key, revoke_key
from app.assistant import Assistant
from tests.conftest import FakeLlama, post_json, run

import pytest


def test_keys_are_stored_hashed_and_verified(tmp_path):
    file = tmp_path / "keys.json"
    key, record = create_key("Acme Farms", file=file)
    assert key.startswith("bsk_") and len(key.split("_")[1]) == 8 and len(key.split("_")[2]) == 48
    assert key.split("_")[2] not in file.read_text(), "the secret is not stored"
    store = FileKeyStore(file)
    assert run(store.verify(key))["id"] == record["id"]
    assert run(store.verify(key[:-1] + ("1" if key.endswith("0") else "0"))) is None
    assert run(store.verify("not-a-key")) is None


def test_a_revoked_key_stops_working_without_a_restart(tmp_path):
    file = tmp_path / "keys.json"
    key, record = create_key("Acme", file=file)
    store = FileKeyStore(file)
    assert run(store.verify(key))
    revoke_key(record["id"], file)
    later = time.time() + 2  # make sure the mtime changes even on coarse filesystems
    os.utime(file, (later, later))
    assert run(store.verify(key)) is None
    assert read_keys(file)[0]["revokedAt"]


def test_the_file_format_matches_the_node_version(tmp_path):
    file = tmp_path / "keys.json"
    _, record = create_key("Acme", nickname="acme", rate_limit_per_minute="12", file=file)
    saved = json.loads(file.read_text())["keys"][0]
    assert set(saved) == {"id", "name", "nickname", "hash", "rateLimitPerMinute", "createdAt", "revokedAt", "lastUsedAt"}
    assert saved["rateLimitPerMinute"] == 12
    assert saved["createdAt"].endswith("Z") and len(saved["createdAt"]) == 24, "e.g. 2026-12-22T09:50:16.119Z"
    assert (file.stat().st_mode & 0o777) == 0o600


def test_the_server_accepts_customer_keys_names_their_site_and_rate_limits_them(tmp_path, client_for):
    file = tmp_path / "keys.json"
    key, _ = create_key("Acme Farms", rate_limit_per_minute=2, file=file)
    llama = FakeLlama({"content": "Hi"}, "fake")
    client = client_for(token="internal", assistant=Assistant(llama), model="fake", key_store=FileKeyStore(file))
    call = lambda auth: post_json(client, "/v1/assist", {"messages": [{"role": "user", "content": "hi"}], "context": {}}, auth)
    assert call(key).status_code == 200
    assert "Acme Farms's website" in llama.calls[0]["messages"][0]["content"]
    assert call(key).status_code == 200
    limited = call(key)
    assert (limited.status_code, limited.headers["retry-after"]) == (429, "60")
    assert call("internal").status_code == 200, "the webapp's token isn't rate-limited"
    assert "Penguin assistant" in llama.calls[2]["messages"][0]["content"]
    assert call("bsk_00000000_" + "0" * 48).status_code == 401


def test_keys_json_nicknames_work_the_same_way(tmp_path):
    file = tmp_path / "keys.json"
    _, record = create_key("Acme", nickname="acme", file=file)
    with pytest.raises(ValueError, match="already used"):
        create_key("X", nickname="ACME", file=file)
    assert rename_key("acme", "acme-prod", file)["id"] == record["id"]
    assert revoke_key("acme-prod", file)["id"] == record["id"]
    assert create_key("Y", nickname="acme-prod", file=file)[1]["nickname"]
