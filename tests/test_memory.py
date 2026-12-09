from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.memory import ConversationStore


@pytest.fixture
def store(tmp_path: Path) -> ConversationStore:
    conversation_store = ConversationStore(tmp_path / "memory.db")
    conversation_store.initialize()
    return conversation_store


def test_create_and_get(store: ConversationStore) -> None:
    conversation = store.create(title="  A plan  ", provider="cloud")
    assert conversation.title == "A plan"

    fetched = store.get(conversation.id)
    assert fetched is not None
    assert fetched.provider == "cloud"
    assert fetched.messages == []


def test_default_title_is_derived_from_first_message(store: ConversationStore) -> None:
    conversation = store.create()
    assert conversation.title == "New conversation"

    store.add_message(conversation.id, "user", "How do I plan a research project?")
    store.add_message(conversation.id, "assistant", "Start with a question.")

    fetched = store.get(conversation.id)
    assert fetched is not None
    assert fetched.title == "How do I plan a research project?"
    assert len(fetched.messages) == 2
    assert fetched.messages[1].role == "assistant"


def test_explicit_title_is_not_overwritten(store: ConversationStore) -> None:
    conversation = store.create(title="Kept title")
    store.add_message(conversation.id, "user", "Something else")
    fetched = store.get(conversation.id)
    assert fetched is not None
    assert fetched.title == "Kept title"


def test_long_titles_are_truncated(store: ConversationStore) -> None:
    conversation = store.create()
    store.add_message(conversation.id, "user", "word " * 40)
    fetched = store.get(conversation.id)
    assert fetched is not None
    assert len(fetched.title) <= 64
    assert fetched.title.endswith("…")


def test_history_is_limited_to_the_most_recent_messages(
    store: ConversationStore,
) -> None:
    conversation = store.create()
    for index in range(5):
        store.add_message(conversation.id, "user", f"message {index}")

    history = store.history(conversation.id, 3)
    assert [message.content for message in history] == [
        "message 2",
        "message 3",
        "message 4",
    ]


def test_add_message_to_unknown_conversation_returns_none(
    store: ConversationStore,
) -> None:
    assert store.add_message("missing", "user", "hello") is None


def test_delete_cascades_messages(store: ConversationStore) -> None:
    conversation = store.create()
    store.add_message(conversation.id, "user", "hello")
    assert store.delete(conversation.id) is True
    assert store.get(conversation.id) is None

    with sqlite3.connect(store.path) as connection:
        remaining = connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    assert remaining == 0


def test_list_orders_by_recent_activity(store: ConversationStore) -> None:
    older = store.create(title="Older")
    newer = store.create(title="Newer")
    store.add_message(older.id, "user", "bump the older conversation")

    listed = store.list()
    assert [summary.id for summary in listed] == [older.id, newer.id]
    assert listed[0].message_count == 1


def test_purge_expired_respects_retention(store: ConversationStore) -> None:
    conversation = store.create()
    stale = (datetime.now(UTC) - timedelta(days=10)).isoformat(timespec="seconds")
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (stale, conversation.id),
        )

    assert store.purge_expired(30) == 0
    assert store.purge_expired(0) == 0
    assert store.purge_expired(7) == 1
    assert store.get(conversation.id) is None


def test_clear_removes_everything(store: ConversationStore) -> None:
    store.create()
    store.create()
    assert store.clear() == 2
    assert store.list() == []
