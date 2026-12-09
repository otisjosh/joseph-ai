from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.knowledge import KnowledgeStore
from app.main import create_app
from app.memory import ConversationStore
from tests.stub_provider import StubProvider

URL = os.getenv("JOSEPH_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not URL or "test" not in URL.rsplit("/", 1)[-1],
    reason="Set JOSEPH_TEST_DATABASE_URL to a disposable test database.",
)


@pytest.fixture
def database() -> Iterator[Database]:
    database = Database(url=URL)
    _drop_tables(database)
    try:
        yield database
    finally:
        _drop_tables(database)


def _drop_tables(database: Database) -> None:
    with database.connect() as connection:
        connection.execute(
            "DROP TABLE IF EXISTS chunks, documents, messages, conversations"
        )


def test_conversations_round_trip(database: Database) -> None:
    store = ConversationStore(database)
    store.initialize()

    conversation = store.create(title="Postgres", provider="cloud")
    message = store.add_message(conversation.id, "user", "Hello")
    assert message is not None
    assert message.id > 0

    fetched = store.get(conversation.id)
    assert fetched is not None
    assert fetched.messages[0].content == "Hello"
    assert store.list()[0].message_count == 1
    assert [item.content for item in store.history(conversation.id, 10)] == ["Hello"]

    assert store.delete(conversation.id) is True
    assert store.get(conversation.id) is None


def test_knowledge_round_trip(database: Database) -> None:
    store = KnowledgeStore(database)
    store.initialize()

    document = store.add(
        name="notes.md",
        provider="local",
        model="test-embed",
        size=12,
        chunks=["quorum reads"],
        embeddings=[[1.0, 0.0, 0.0]],
    )
    assert document.id > 0
    assert store.count("local", "test-embed") == 1

    matches = store.search(
        "local", "test-embed", [1.0, 0.0, 0.0], limit=4, min_score=0.5
    )
    assert [(match.name, match.content) for match in matches] == [
        ("notes.md", "quorum reads")
    ]

    assert store.delete(document.id) is True
    assert store.count("local", "test-embed") == 0


def test_app_uses_postgres(database: Database, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_url=URL,
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/meta").json()["storage"] == "postgresql"

        conversation = client.post("/api/conversations", json={}).json()
        response = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            json={"message": "Hello from the app"},
        )
        assert response.status_code == 200

        upload = client.post(
            "/api/documents",
            json={"name": "orion.md", "text": "Orion uses quorum reads."},
        )
        assert upload.status_code == 201

    with database.connect() as connection:
        messages = connection.execute(
            "SELECT COUNT(*) AS total FROM messages"
        ).fetchone()
        chunks = connection.execute("SELECT COUNT(*) AS total FROM chunks").fetchone()
    assert messages["total"] == 2
    assert chunks["total"] == 1
