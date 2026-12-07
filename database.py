"""SQLite connection and schema initialization for Proof Work."""

from __future__ import annotations

import sqlite3
from pathlib import Path


SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def get_db(database_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with foreign key enforcement enabled."""
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(database_path: str | Path) -> None:
    """Create the database tables if they do not already exist."""
    with get_db(database_path) as connection:
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
