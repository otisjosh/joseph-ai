from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class Database:
    """A small adapter over SQLite and PostgreSQL.

    Queries use ``?`` placeholders; PostgreSQL connections translate them to
    ``%s``. Rows are mapping-like on both backends.
    """

    def __init__(self, url: str = "", sqlite_path: str | Path | None = None) -> None:
        self.url = (url or "").strip()
        if self.url.startswith("postgres://"):
            self.url = "postgresql://" + self.url[len("postgres://") :]
        self.is_postgres = self.url.startswith("postgresql://")
        if self.url and not self.is_postgres:
            raise ValueError(
                "JOSEPH_DATABASE_URL must start with postgresql:// or postgres://."
            )
        self.sqlite_path = Path(sqlite_path) if sqlite_path else None
        if not self.is_postgres and self.sqlite_path is None:
            raise ValueError("A SQLite path or PostgreSQL URL is required.")

    @contextmanager
    def connect(self) -> Iterator[Connection]:
        if self.is_postgres:
            import psycopg
            from psycopg.rows import dict_row

            raw = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10)
        else:
            assert self.sqlite_path is not None
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            raw = sqlite3.connect(self.sqlite_path, timeout=10)
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys = ON")

        connection = Connection(raw, self.is_postgres)
        try:
            yield connection
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()


class Connection:
    def __init__(self, raw: Any, postgres: bool) -> None:
        self.raw = raw
        self.postgres = postgres

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Cursor:
        if self.postgres:
            sql = sql.replace("?", "%s")
        return Cursor(self.raw.execute(sql, tuple(params)))

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        if self.postgres:
            sql = sql.replace("?", "%s")
        self.raw.cursor().executemany(sql, [tuple(row) for row in rows])

    def executescript(self, script: str) -> None:
        if not self.postgres:
            self.raw.executescript(script)
            return
        for statement in script.split(";"):
            statement = statement.strip()
            if statement:
                self.raw.execute(statement)

    def insert_id(self, sql: str, params: Sequence[Any]) -> int:
        if self.postgres:
            row = self.execute(f"{sql} RETURNING id", params).fetchone()
            if row is None:
                raise RuntimeError("The insert did not return an id.")
            return int(row["id"])
        cursor = self.execute(sql, params)
        return int(cursor.lastrowid)


class Cursor:
    def __init__(self, raw: Any) -> None:
        self.raw = raw

    def fetchone(self) -> Any:
        return self.raw.fetchone()

    def fetchall(self) -> list[Any]:
        return self.raw.fetchall()

    @property
    def lastrowid(self) -> int | None:
        return self.raw.lastrowid

    @property
    def rowcount(self) -> int:
        return self.raw.rowcount
