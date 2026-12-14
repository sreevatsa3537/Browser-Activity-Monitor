import sqlite3
from pathlib import Path
from datetime import datetime


class EventDatabase:
    """Small SQLite event store. Each operation uses its own connection."""

    def __init__(self, db_path=None):
        if db_path is None:
            db_path = Path.home() / "BrowserKeyboardMonitor" / "activity.sqlite3"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(str(self.db_path), timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._connect() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL
                        CHECK(event_type IN ('site_visit', 'keyboard_test')),
                    domain TEXT NOT NULL,
                    event_timestamp INTEGER NOT NULL,
                    key_name TEXT,
                    field_tag TEXT,
                    field_type TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            con.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_timestamp
                ON events(event_timestamp DESC)
            """)
            con.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_domain
                ON events(domain)
            """)

    def insert_event(self, event):
        event_type = event["event_type"]
        with self._connect() as con:
            cursor = con.execute("""
                INSERT INTO events (
                    event_type, domain, event_timestamp,
                    key_name, field_tag, field_type
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, (
                event_type,
                event["domain"],
                event["timestamp"],
                event.get("key"),
                event.get("tag"),
                event.get("field_type"),
            ))
            return cursor.lastrowid

    def recent_events(self, limit=500):
        with self._connect() as con:
            rows = con.execute("""
                SELECT id, event_type, domain, event_timestamp,
                       key_name, field_tag, field_type, created_at
                FROM events
                ORDER BY event_timestamp DESC, id DESC
                LIMIT ?
            """, (max(1, min(int(limit), 5000)),)).fetchall()
            return [dict(row) for row in rows]

    def clear(self):
        with self._connect() as con:
            con.execute("DELETE FROM events")

    def count(self):
        with self._connect() as con:
            return con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
