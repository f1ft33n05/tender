import sqlite3
from pathlib import Path
from datetime import datetime, timezone

class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._initialize()

    def connect(self):
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    def _initialize(self):
        with self.connect() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS applications (
                    order_id TEXT PRIMARY KEY,
                    due_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    last_checked_utc TEXT NOT NULL,
                    last_error TEXT
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    order_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    status TEXT NOT NULL,
                    local_path TEXT,
                    last_attempt_utc TEXT NOT NULL,
                    error TEXT,
                    PRIMARY KEY (order_id, filename)
                )
            """)

    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def update_application(self, order_id, due_date, status, error=None):
        with self.connect() as con:
            con.execute("""
                INSERT INTO applications(order_id, due_date, status, last_checked_utc, last_error)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    due_date=excluded.due_date,
                    status=excluded.status,
                    last_checked_utc=excluded.last_checked_utc,
                    last_error=excluded.last_error
            """, (order_id, due_date, status, self.now(), error))

    def update_document(self, order_id, filename, status, local_path=None, error=None):
        with self.connect() as con:
            con.execute("""
                INSERT INTO documents(order_id, filename, status, local_path, last_attempt_utc, error)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id, filename) DO UPDATE SET
                    status=excluded.status,
                    local_path=excluded.local_path,
                    last_attempt_utc=excluded.last_attempt_utc,
                    error=excluded.error
            """, (order_id, filename, status, str(local_path) if local_path else None,
                  self.now(), error))
