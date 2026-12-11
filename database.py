"""SQLite connection and schema initialization for ProVenEthic."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


SCHEMA_PATH = Path(__file__).with_name("schema.sql")


@contextmanager
def get_db(database_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection, committing or rolling back and always closing it."""
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
    except Exception:
        connection.rollback()
        raise
    else:
        connection.commit()
    finally:
        connection.close()


def init_db(database_path: str | Path) -> None:
    """Create the database tables if they do not already exist."""
    with get_db(database_path) as connection:
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        # Keep existing local databases usable when new profile/project fields
        # are added. SQLite supports adding these non-null columns with defaults.
        migrations = {
            "users": {"email_verified_at": "TEXT"},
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
                "opportunity_type": "TEXT NOT NULL DEFAULT 'project' CHECK (opportunity_type IN ('internship', 'volunteer', 'project'))",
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
        # One-time removal migration: existing accounts remain usable, including
        # accounts awaiting verification or approval under the previous build.
        migrated = connection.execute("SELECT 1 FROM app_migrations WHERE version=2").fetchone()
        if not migrated:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("UPDATE users SET email_verified_at=COALESCE(email_verified_at, created_at)")

            user_columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)")}
            approval_columns = {"approval_status", "approval_note", "approval_updated_at", "approval_updated_by"}
            if user_columns & approval_columns:
                connection.execute("DROP INDEX IF EXISTS idx_users_approval")
                connection.execute(
                    "CREATE TABLE users__new ("
                    "id INTEGER PRIMARY KEY, "
                    "email TEXT NOT NULL COLLATE NOCASE UNIQUE, "
                    "password_hash TEXT NOT NULL, "
                    "role TEXT NOT NULL CHECK (role IN ('photographer', 'business', 'admin')), "
                    "email_verified_at TEXT, "
                    "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
                )
                connection.execute(
                    "INSERT INTO users__new (id, email, password_hash, role, email_verified_at, created_at) "
                    "SELECT id, email, password_hash, role, email_verified_at, created_at FROM users"
                )
                connection.execute("DROP TABLE users")
                connection.execute("ALTER TABLE users__new RENAME TO users")

            profile_columns = {row["name"] for row in connection.execute("PRAGMA table_info(photographer_profiles)")}
            if "approval_status" in profile_columns:
                connection.execute("ALTER TABLE photographer_profiles DROP COLUMN approval_status")
            connection.execute("INSERT INTO app_migrations (version) VALUES (2)")
            connection.commit()
            connection.execute("PRAGMA foreign_keys = ON")
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise sqlite3.IntegrityError("Account migration left invalid foreign key references")
