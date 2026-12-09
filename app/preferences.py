from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.db import Database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS preferences (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class MemoryPreferences:
    history_limit: int
    retention_days: int

    def as_dict(self) -> dict[str, int]:
        return {
            "history_limit": self.history_limit,
            "retention_days": self.retention_days,
        }


class PreferenceStore:
    """Small persistent key/value store for runtime preferences."""

    def __init__(self, target: Database | str | Path) -> None:
        if isinstance(target, Database):
            self.db = target
        elif isinstance(target, str) and target.startswith(
            ("postgresql://", "postgres://")
        ):
            self.db = Database(url=target)
        else:
            self.db = Database(sqlite_path=target)

    def initialize(self) -> None:
        with self.db.connect() as connection:
            connection.executescript(_SCHEMA)

    def _read_int(self, key: str, default: int, minimum: int, maximum: int) -> int:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT value FROM preferences WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            value = int(row["value"])
        except (TypeError, ValueError):
            return default
        return max(minimum, min(maximum, value))

    def _write_int(self, key: str, value: int) -> None:
        text = str(value)
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM preferences WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                connection.execute(
                    "INSERT INTO preferences (key, value) VALUES (?, ?)",
                    (key, text),
                )
            else:
                connection.execute(
                    "UPDATE preferences SET value = ? WHERE key = ?", (text, key)
                )

    def memory(self, settings: Settings) -> MemoryPreferences:
        return MemoryPreferences(
            history_limit=self._read_int(
                "memory.history_limit",
                settings.joseph_history_limit,
                1,
                100,
            ),
            retention_days=self._read_int(
                "memory.retention_days",
                settings.joseph_retention_days,
                0,
                3650,
            ),
        )

    def set_memory(
        self,
        settings: Settings,
        history_limit: int | None = None,
        retention_days: int | None = None,
    ) -> MemoryPreferences:
        if history_limit is not None:
            if not 1 <= history_limit <= 100:
                raise ValueError("History limit must be between 1 and 100.")
            self._write_int("memory.history_limit", history_limit)
        if retention_days is not None:
            if not 0 <= retention_days <= 3650:
                raise ValueError("Retention must be between 0 and 3650 days.")
            self._write_int("memory.retention_days", retention_days)
        return self.memory(settings)
