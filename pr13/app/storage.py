"""SQLite-сховище. Схема створюється при старті. Абстракція — клас Storage."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS checklists (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    source_text TEXT NOT NULL,
    project_name TEXT,
    timezone TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    checklist_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    payload TEXT NOT NULL,
    origin TEXT NOT NULL,
    edited INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (checklist_id, version),
    FOREIGN KEY (checklist_id) REFERENCES checklists(id)
);
CREATE TABLE IF NOT EXISTS idempotency (
    key TEXT PRIMARY KEY,
    body_hash TEXT NOT NULL,
    checklist_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS budget (
    day TEXT PRIMARY KEY,
    calls INTEGER NOT NULL,
    tokens INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS circuit (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL,
    failures INTEGER NOT NULL,
    opened_at TEXT,
    probe_in_flight INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cache_entries (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
INSERT OR IGNORE INTO circuit (id, state, failures, opened_at, probe_in_flight)
VALUES (1, 'closed', 0, NULL, 0);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # Для :memory: тримаємо один конекшн, інакше схема зникає.
        self._mem: sqlite3.Connection | None = None
        if self.path == ":memory:":
            self._mem = sqlite3.connect(self.path, check_same_thread=False)
            self._mem.row_factory = sqlite3.Row
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if self._mem is not None:
            yield self._mem
            self._mem.commit()
            return
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def insert_checklist(
        self,
        checklist_id: str,
        owner_id: str,
        source_text: str,
        project_name: Optional[str],
        timezone_name: Optional[str],
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO checklists (id, owner_id, source_text, project_name, timezone, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (checklist_id, owner_id, source_text, project_name, timezone_name, _now()),
            )

    def add_version(self, checklist_id: str, version: int, payload: dict, origin: str, edited: bool) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO versions (checklist_id, version, payload, origin, edited, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (checklist_id, version, json.dumps(payload, ensure_ascii=False), origin, int(edited), _now()),
            )

    def get_checklist(self, checklist_id: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM checklists WHERE id = ?", (checklist_id,)).fetchone()
            if not row:
                return None
            ver = conn.execute(
                "SELECT * FROM versions WHERE checklist_id = ? ORDER BY version DESC LIMIT 1",
                (checklist_id,),
            ).fetchone()
            data = dict(row)
            data["current"] = dict(ver) if ver else None
            return data

    def list_versions(self, checklist_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT version, origin, edited, created_at FROM versions WHERE checklist_id = ? ORDER BY version",
                (checklist_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_version(self, checklist_id: str, version: int) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM versions WHERE checklist_id = ? AND version = ?",
                (checklist_id, version),
            ).fetchone()
            return dict(row) if row else None

    def next_version(self, checklist_id: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(version) AS m FROM versions WHERE checklist_id = ?",
                (checklist_id,),
            ).fetchone()
            return int(row["m"] or 0) + 1

    def put_idempotency(self, key: str, body_hash: str, checklist_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO idempotency (key, body_hash, checklist_id, created_at) VALUES (?, ?, ?, ?)",
                (key, body_hash, checklist_id, _now()),
            )

    def get_idempotency(self, key: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idempotency WHERE key = ?", (key,)).fetchone()
            return dict(row) if row else None

    def add_budget(self, day: str, calls: int, tokens: int) -> tuple[int, int]:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO budget (day, calls, tokens) VALUES (?, 0, 0) ON CONFLICT(day) DO NOTHING",
                (day,),
            )
            conn.execute(
                "UPDATE budget SET calls = calls + ?, tokens = tokens + ? WHERE day = ?",
                (calls, tokens, day),
            )
            row = conn.execute("SELECT calls, tokens FROM budget WHERE day = ?", (day,)).fetchone()
            return int(row["calls"]), int(row["tokens"])

    def get_budget(self, day: str) -> tuple[int, int]:
        with self.connect() as conn:
            row = conn.execute("SELECT calls, tokens FROM budget WHERE day = ?", (day,)).fetchone()
            if not row:
                return 0, 0
            return int(row["calls"]), int(row["tokens"])

    def get_circuit(self) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM circuit WHERE id = 1").fetchone()
            return dict(row)

    def set_circuit(self, state: str, failures: int, opened_at: Optional[str], probe: int = 0) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE circuit SET state = ?, failures = ?, opened_at = ?, probe_in_flight = ? WHERE id = 1",
                (state, failures, opened_at, probe),
            )

    def cache_get(self, key: str) -> Optional[dict]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload, expires_at FROM cache_entries WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] < _now():
                conn.execute("DELETE FROM cache_entries WHERE cache_key = ?", (key,))
                return None
            return json.loads(row["payload"])

    def cache_put(self, key: str, payload: dict, expires_at: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache_entries (cache_key, payload, expires_at) VALUES (?, ?, ?)",
                (key, json.dumps(payload, ensure_ascii=False), expires_at),
            )

    def cache_delete(self, key: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM cache_entries WHERE cache_key = ?", (key,))
