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
        # Keep existing local databases usable when new profile/project fields
        # are added. SQLite supports adding these non-null columns with defaults.
        migrations = {
            "photographer_profiles": {
                "full_name": "TEXT NOT NULL DEFAULT ''",
                "location": "TEXT NOT NULL DEFAULT ''",
                "specialties": "TEXT NOT NULL DEFAULT ''",
                "experience": "TEXT NOT NULL DEFAULT ''",
                "profile_image": "TEXT NOT NULL DEFAULT ''",
            },
            "portfolio_items": {
                "title": "TEXT NOT NULL DEFAULT ''",
                "description": "TEXT NOT NULL DEFAULT ''",
            },
            "projects": {
                "deliverables": "TEXT NOT NULL DEFAULT ''",
                "instructions": "TEXT NOT NULL DEFAULT ''",
            },
            "assessments": {"skill_score": "REAL"},
        }
        for table, columns in migrations.items():
            present = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            for column, definition in columns.items():
                if column not in present:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
