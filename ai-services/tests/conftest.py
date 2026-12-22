import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def run(coro):
    return asyncio.run(coro)


class FakeLlama:
    """Answers every chat with one message and remembers the requests."""

    def __init__(self, message: dict, model: str = "fake-llama"):
        self.message = message
        self.model = model
        self.calls: list = []

    async def chat(self, messages, tools):
        self.calls.append({"messages": messages, "tools": tools})
        return self.message


class EmptyKeys:
    kind = "file"

    async def verify(self, presented):
        return None

    async def close(self):
        pass


@pytest.fixture
def client_for():
    """client_for(**create_app kwargs) -> a TestClient; closed after the test."""
    made = []

    def make(**kwargs):
        kwargs.setdefault("key_store", EmptyKeys())
        kwargs.setdefault("user_keys", None)
        client = TestClient(create_app(**kwargs))
        made.append(client)
        return client

    yield make
    for client in made:
        client.close()


def post_json(client, path, body, token):
    return client.post(path, content=json.dumps(body), headers={"Authorization": f"Bearer {token}"})


__all__ = ["run", "FakeLlama", "EmptyKeys", "post_json", "SimpleNamespace"]
