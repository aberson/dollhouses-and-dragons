"""SQLite for auth data only (``data/app.db``): connect and create the section 3 tables.

Adapted from the toybox project (MIT), same author.

The tables are created idempotently at startup (``CREATE TABLE IF NOT EXISTS``); v0 has no
migration runner. The connection helper applies WAL, ``synchronous=NORMAL``, foreign keys and a
busy timeout, and returns rows as :class:`sqlite3.Row`.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Final

DB_FILENAME: Final = "app.db"

_PRAGMAS: Final[tuple[str, ...]] = (
    "PRAGMA journal_mode=WAL;",
    "PRAGMA synchronous=NORMAL;",
    "PRAGMA foreign_keys=ON;",
    "PRAGMA busy_timeout=5000;",
)

# The tables of plan section 3, verbatim. Child tokens carry ``campaign_id, session_id, seat``.
SCHEMA: Final[tuple[str, ...]] = (
    "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);",
    """CREATE TABLE IF NOT EXISTS auth_tokens (
  token_hash TEXT PRIMARY KEY, scope TEXT NOT NULL CHECK (scope IN ('parent','child')),
  campaign_id TEXT, session_id TEXT, seat TEXT,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT);""",
    """CREATE TABLE IF NOT EXISTS pairing_codes (
  code TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, session_id TEXT NOT NULL,
  seat TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT);""",
)

TABLES: Final = ("settings", "auth_tokens", "pairing_codes")


def db_path(data_dir: Path) -> Path:
    """The auth database file inside the data directory."""
    return data_dir / DB_FILENAME


def connect(path: Path, *, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open ``path`` with the pragmas applied and ``row_factory=sqlite3.Row``.

    ``check_same_thread=False`` is needed by FastAPI dependencies: the setup, the sync handler
    and the teardown of one request may run on different threadpool workers.
    """
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    for pragma in _PRAGMAS:
        conn.execute(pragma)
    return conn


def init_db(path: Path) -> None:
    """Create the data directory (if needed) and the tables; running it again changes nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        with conn:
            for statement in SCHEMA:
                conn.execute(statement)
    finally:
        conn.close()


__all__ = ["DB_FILENAME", "SCHEMA", "TABLES", "connect", "db_path", "init_db"]
