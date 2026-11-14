"""SQLite persistence layer: schema, connection handling and batching helpers."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    identity        TEXT    NOT NULL UNIQUE,
    ip_address      TEXT,
    mac_address     TEXT,
    hostname        TEXT,
    manufacturer    TEXT,
    device_type     TEXT,
    label           TEXT,
    description     TEXT,
    group_name      TEXT,
    tags            TEXT,
    favorite        INTEGER NOT NULL DEFAULT 0,
    monitored       INTEGER NOT NULL DEFAULT 1,
    ping_interval   INTEGER,
    status          TEXT    NOT NULL DEFAULT 'unknown',
    first_seen      REAL    NOT NULL,
    last_seen       REAL,
    last_online     REAL
);
CREATE INDEX IF NOT EXISTS idx_devices_ip ON devices(ip_address);

CREATE TABLE IF NOT EXISTS ping_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   INTEGER NOT NULL,
    latency_ms  REAL,
    packet_loss REAL,
    success     INTEGER NOT NULL,
    timestamp   REAL    NOT NULL,
    FOREIGN KEY(device_id) REFERENCES devices(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_ping_device_time ON ping_history(device_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_ping_time ON ping_history(timestamp);

CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   INTEGER,
    event_type  TEXT    NOT NULL,
    severity    TEXT    NOT NULL,
    message     TEXT    NOT NULL,
    timestamp   REAL    NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(device_id) REFERENCES devices(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_alerts_time ON alerts(timestamp);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Database:
    """Thread safe thin wrapper around sqlite3.

    The application is write-light (batched ping rows once every few seconds)
    and read-heavy, so a single connection guarded by a lock in WAL mode is
    both simple and fast enough.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    # -- primitives ---------------------------------------------------------
    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        with self._lock:
            self.conn.executemany(sql, rows)
            self.conn.commit()

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.conn.execute(sql, params))

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    # -- settings -----------------------------------------------------------
    def get_settings(self) -> dict[str, str]:
        return {row["key"]: row["value"] for row in self.query("SELECT key, value FROM settings")}

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    # -- maintenance --------------------------------------------------------
    def prune_history(self, retention_days: int) -> int:
        cutoff = time.time() - retention_days * 86400
        cur = self.execute("DELETE FROM ping_history WHERE timestamp < ?", (cutoff,))
        return cur.rowcount or 0

    def close(self) -> None:
        with self._lock:
            try:
                self.conn.commit()
            except sqlite3.Error:
                pass
            self.conn.close()
