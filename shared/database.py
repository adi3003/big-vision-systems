"""One SQLite file per system. SQLite is part of Python, so there is no database server to install."""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

# Tables that every system has. Times are text like "2026-12-29 10:00:05", so SQLite can sort and group them.
COMMON_TABLES = """
CREATE TABLE IF NOT EXISTS cameras (
    name TEXT PRIMARY KEY, setup TEXT NOT NULL DEFAULT '{}', picture TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY,
    camera TEXT NOT NULL,
    name TEXT NOT NULL,                      -- the name of the uploaded file
    file TEXT NOT NULL,                      -- our own name for it, in data/videos. Empty when it was deleted
    recorded_at TEXT NOT NULL,               -- the real time of the first picture
    added_at TEXT NOT NULL,                  -- when it was put into the system
    status TEXT NOT NULL DEFAULT 'waiting',  -- waiting, running, done, failed or stopped
    progress REAL NOT NULL DEFAULT 0,        -- from 0 to 1
    message TEXT NOT NULL DEFAULT '',        -- why it failed
    result TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    video INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    camera TEXT NOT NULL,
    kind TEXT NOT NULL,
    at TEXT NOT NULL,
    seconds REAL NOT NULL,                   -- the place in the video
    text TEXT NOT NULL,
    picture TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    state TEXT NOT NULL DEFAULT 'new',       -- new, confirmed or false alarm
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS events_by_time ON events(at);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Database:
    """A small layer over sqlite3. One connection is shared by all threads, so a lock lets only one of them in."""

    def __init__(self, path: Path, tables: str = ""):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")      # a power cut does not damage the file
        self.connection.executescript(COMMON_TABLES + tables)

    def rows(self, sql: str, values=()) -> list[dict]:
        with self.lock:
            return [dict(row) for row in self.connection.execute(sql, values)]

    def row(self, sql: str, values=()) -> dict | None:
        found = self.rows(sql, values)
        return found[0] if found else None

    def run(self, sql: str, values=()) -> int:
        """Change something. Returns how many rows were changed."""
        with self.lock:
            return self.connection.execute(sql, values).rowcount

    def insert(self, table: str, **values) -> int:
        """Add one row and return its number. Table and column names come from our code, never from a visitor."""
        names, marks = ", ".join(values), ", ".join("?" * len(values))
        with self.lock:
            return self.connection.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(values.values())).lastrowid

    @contextmanager
    def together(self):
        """All changes inside this block are saved together, or none of them."""
        with self.lock:
            self.connection.execute("BEGIN")
            try:
                yield
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            self.connection.execute("COMMIT")


def where(**limits) -> tuple[str, list]:
    """Build the WHERE part of a question. An empty limit is left out.

    where(camera="Door", at_from="2026-12-01") gives ("WHERE camera = ? AND at >= ?", ["Door", "2026-12-01"]).
    """
    parts, values = [], []
    for name, value in limits.items():
        if value is None or value == "":
            continue
        if name.endswith("_from"):
            parts.append(f"{name.removesuffix('_from')} >= ?")
        elif name.endswith("_to"):
            parts.append(f"{name.removesuffix('_to')} < ?")
        else:
            parts.append(f"{name} = ?")
        values.append(value)
    return ("WHERE " + " AND ".join(parts) if parts else ""), values
