from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.db import Database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    provider    TEXT NOT NULL,
    owner       TEXT NOT NULL DEFAULT 'local',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    provider        TEXT,
    model           TEXT,
    sources         TEXT,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages (conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations (updated_at);
"""

_POSTGRES_SCHEMA = _SCHEMA.replace(
    "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY"
)

_DEFAULT_TITLE = "New conversation"
_TITLE_LIMIT = 64
_OWNER_LIMIT = 80


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class Message:
    id: int
    role: str
    content: str
    provider: str | None
    model: str | None
    created_at: str
    sources: list[dict[str, object]] | None = None


@dataclass(frozen=True)
class Conversation:
    id: str
    title: str
    provider: str
    created_at: str
    updated_at: str
    messages: list[Message]


@dataclass(frozen=True)
class ConversationSummary:
    id: str
    title: str
    provider: str
    created_at: str
    updated_at: str
    message_count: int
    last_message_at: str | None


class ConversationStore:
    """Conversation history with bounded retention on SQLite or PostgreSQL.

    Each operation uses its own connection so the store is safe to call from the
    thread pool that FastAPI uses for synchronous endpoints. The owner field
    scopes browser sessions apart; pass ``owner=None`` for admin views.
    """

    def __init__(self, target: Database | str | Path) -> None:
        if isinstance(target, Database):
            self.db = target
        elif isinstance(target, str) and target.startswith(
            ("postgresql://", "postgres://")
        ):
            self.db = Database(url=target)
        else:
            self.db = Database(sqlite_path=target)

    @property
    def path(self) -> Path | None:
        return self.db.sqlite_path

    def initialize(self) -> None:
        schema = _POSTGRES_SCHEMA if self.db.is_postgres else _SCHEMA
        with self.db.connect() as connection:
            if not self.db.is_postgres:
                connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(schema)
            if self.db.is_postgres:
                connection.execute(
                    "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS"
                    " owner TEXT NOT NULL DEFAULT 'local'"
                )
            else:
                columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(conversations)"
                    ).fetchall()
                }
                if "owner" not in columns:
                    connection.execute(
                        "ALTER TABLE conversations ADD COLUMN"
                        " owner TEXT NOT NULL DEFAULT 'local'"
                    )
                message_columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(messages)"
                    ).fetchall()
                }
                if "sources" not in message_columns:
                    connection.execute("ALTER TABLE messages ADD COLUMN sources TEXT")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_conversations_owner"
                " ON conversations (owner, updated_at)"
            )

    def create(
        self, title: str | None = None, provider: str = "local", owner: str = "local"
    ) -> Conversation:
        conversation_id = uuid.uuid4().hex
        now = utc_now()
        clean_title = (title or "").strip()[:_TITLE_LIMIT] or _DEFAULT_TITLE
        clean_owner = (owner or "local")[:_OWNER_LIMIT]
        with self.db.connect() as connection:
            connection.execute(
                "INSERT INTO conversations"
                " (id, title, provider, owner, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (conversation_id, clean_title, provider, clean_owner, now, now),
            )
        return Conversation(
            id=conversation_id,
            title=clean_title,
            provider=provider,
            created_at=now,
            updated_at=now,
            messages=[],
        )

    def list(self, limit: int = 50, owner: str = "local") -> list[ConversationSummary]:
        return self._list(limit, owner)

    def list_all(self, limit: int = 50) -> list[ConversationSummary]:
        return self._list(limit, None)

    def _list(self, limit: int, owner: str | None) -> list[ConversationSummary]:
        where = "WHERE c.owner = ?" if owner is not None else ""
        params: tuple[object, ...] = (owner, limit) if owner is not None else (limit,)
        with self.db.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT c.id, c.title, c.provider, c.created_at, c.updated_at,
                       COUNT(m.id) AS message_count,
                       MAX(m.created_at) AS last_message_at
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                {where}
                GROUP BY c.id
                ORDER BY c.updated_at DESC, c.created_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [
            ConversationSummary(
                id=row["id"],
                title=row["title"],
                provider=row["provider"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                message_count=row["message_count"],
                last_message_at=row["last_message_at"],
            )
            for row in rows
        ]

    def get(self, conversation_id: str, owner: str = "local") -> Conversation | None:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT id, title, provider, created_at, updated_at"
                " FROM conversations WHERE id = ? AND owner = ?",
                (conversation_id, owner),
            ).fetchone()
            if row is None:
                return None
            message_rows = connection.execute(
                "SELECT id, role, content, provider, model, sources, created_at"
                " FROM messages WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()
        return Conversation(
            id=row["id"],
            title=row["title"],
            provider=row["provider"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            messages=[
                Message(
                    id=message["id"],
                    role=message["role"],
                    content=message["content"],
                    provider=message["provider"],
                    model=message["model"],
                    created_at=message["created_at"],
                    sources=_parse_sources(message["sources"]),
                )
                for message in message_rows
            ],
        )

    def history(
        self, conversation_id: str, limit: int, owner: str = "local"
    ) -> list[Message]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM (
                    SELECT m.id, m.role, m.content, m.provider, m.model,
                           m.created_at
                    FROM messages m
                    JOIN conversations c ON c.id = m.conversation_id
                    WHERE m.conversation_id = ? AND c.owner = ?
                    ORDER BY m.id DESC
                    LIMIT ?
                ) AS recent ORDER BY id ASC
                """,
                (conversation_id, owner, limit),
            ).fetchall()
        return [
            Message(
                id=row["id"],
                role=row["role"],
                content=row["content"],
                provider=row["provider"],
                model=row["model"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        provider: str | None = None,
        model: str | None = None,
        sources: list[dict[str, object]] | None = None,
        owner: str = "local",
    ) -> Message | None:
        now = utc_now()
        with self.db.connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND owner = ?",
                (conversation_id, owner),
            ).fetchone()
            if exists is None:
                return None
            message_id = connection.insert_id(
                "INSERT INTO messages"
                " (conversation_id, role, content, provider, model, sources, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    conversation_id,
                    role,
                    content,
                    provider,
                    model,
                    json.dumps(sources, ensure_ascii=False) if sources else None,
                    now,
                ),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ? AND owner = ?",
                (now, conversation_id, owner),
            )
            if role == "user":
                connection.execute(
                    "UPDATE conversations SET title = ?"
                    " WHERE id = ? AND owner = ? AND title = ? AND"
                    " (SELECT COUNT(*) FROM messages WHERE conversation_id = ?) = 1",
                    (
                        _derive_title(content),
                        conversation_id,
                        owner,
                        _DEFAULT_TITLE,
                        conversation_id,
                    ),
                )
        return Message(
            id=message_id,
            role=role,
            content=content,
            provider=provider,
            model=model,
            created_at=now,
            sources=sources,
        )

    def delete_message(self, message_id: int) -> bool:
        with self.db.connect() as connection:
            cursor = connection.execute(
                "DELETE FROM messages WHERE id = ?", (message_id,)
            )
        return cursor.rowcount > 0

    def delete(self, conversation_id: str, owner: str = "local") -> bool:
        with self.db.connect() as connection:
            cursor = connection.execute(
                "DELETE FROM conversations WHERE id = ? AND owner = ?",
                (conversation_id, owner),
            )
        return cursor.rowcount > 0

    def clear(self, owner: str = "local") -> int:
        with self.db.connect() as connection:
            cursor = connection.execute(
                "DELETE FROM conversations WHERE owner = ?", (owner,)
            )
        return cursor.rowcount

    def clear_all(self) -> int:
        with self.db.connect() as connection:
            cursor = connection.execute("DELETE FROM conversations")
        return cursor.rowcount

    def purge_expired(self, retention_days: int) -> int:
        if retention_days <= 0:
            return 0
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat(
            timespec="seconds"
        )
        with self.db.connect() as connection:
            cursor = connection.execute(
                "DELETE FROM conversations WHERE updated_at < ?", (cutoff,)
            )
        return cursor.rowcount

    def stats(self, owner: str | None = None) -> dict[str, object]:
        if owner is None:
            with self.db.connect() as connection:
                row = connection.execute(
                    """
                    SELECT COUNT(*) AS conversations,
                           (SELECT COUNT(*) FROM messages) AS messages,
                           (SELECT COALESCE(SUM(LENGTH(content)), 0)
                              FROM messages) AS message_chars,
                           MIN(created_at) AS oldest,
                           MAX(updated_at) AS newest
                    FROM conversations
                    """
                ).fetchone()
        else:
            with self.db.connect() as connection:
                row = connection.execute(
                    """
                    SELECT COUNT(*) AS conversations,
                           (SELECT COUNT(*) FROM messages m
                              JOIN conversations c2 ON c2.id = m.conversation_id
                              WHERE c2.owner = ?) AS messages,
                           (SELECT COALESCE(SUM(LENGTH(m.content)), 0)
                              FROM messages m
                              JOIN conversations c2 ON c2.id = m.conversation_id
                              WHERE c2.owner = ?) AS message_chars,
                           MIN(created_at) AS oldest,
                           MAX(updated_at) AS newest
                    FROM conversations WHERE owner = ?
                    """,
                    (owner, owner, owner),
                ).fetchone()
        return {
            "conversations": int(row["conversations"] or 0),
            "messages": int(row["messages"] or 0),
            "message_chars": int(row["message_chars"] or 0),
            "oldest": row["oldest"],
            "newest": row["newest"],
        }


def _parse_sources(raw: str | None) -> list[dict[str, object]] | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, list) else None


def _derive_title(content: str) -> str:
    title = " ".join(content.split())
    if len(title) <= _TITLE_LIMIT:
        return title or _DEFAULT_TITLE
    return title[: _TITLE_LIMIT - 1].rstrip() + "…"
