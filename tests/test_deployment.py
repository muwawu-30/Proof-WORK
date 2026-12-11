from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app import create_app


CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')
INSTANCE_DIR = Path(__file__).resolve().parents[1] / "instance"


def new_database_path() -> Path:
    return INSTANCE_DIR / f"test-deployment-{uuid4().hex}.sqlite3"


def remove_database(path: Path) -> None:
    for suffix in ("", "-journal", "-shm", "-wal"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


class DeploymentTests(unittest.TestCase):
    def test_production_config_requires_secret_and_uses_environment_values(self):
        with patch.dict(os.environ, {"PROVENETHIC_ENV": "production"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PROVENETHIC_SECRET_KEY"):
                create_app({"DATABASE": str(new_database_path())})

        config = {
            "PROVENETHIC_ENV": "production",
            "PROVENETHIC_SECRET_KEY": "production-test-secret",
            "PROVENETHIC_EMAIL_MODE": "smtp",
            "PROVENETHIC_SKIP_EMAIL_VERIFICATION": "yes",
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "2525",
            "SMTP_USERNAME": "mailer",
            "SMTP_PASSWORD": "mail-secret",
            "SMTP_FROM_EMAIL": "no-reply@example.test",
            "SMTP_USE_TLS": "false",
        }
        database = new_database_path()
        try:
            with patch.dict(os.environ, config, clear=True):
                app = create_app({"DATABASE": str(database)})
        finally:
            remove_database(database)
        self.assertFalse(app.config["DEBUG"])
        self.assertTrue(app.config["SESSION_COOKIE_SECURE"])
        self.assertEqual(app.config["SECRET_KEY"], "production-test-secret")
        self.assertEqual(app.config["PROVENETHIC_EMAIL_MODE"], "smtp")
        self.assertTrue(app.config["PROVENETHIC_SKIP_EMAIL_VERIFICATION"])
        self.assertEqual(app.config["SMTP_PORT"], 2525)
        self.assertFalse(app.config["SMTP_USE_TLS"])

    def test_local_config_gets_a_random_secret_and_debug_stays_off(self):
        first_database = new_database_path()
        second_database = new_database_path()
        try:
            with patch.dict(os.environ, {}, clear=True):
                first = create_app({"DATABASE": str(first_database)})
                second = create_app({"DATABASE": str(second_database)})
        finally:
            remove_database(first_database)
            remove_database(second_database)
        self.assertFalse(first.config["DEBUG"])
        self.assertTrue(first.config["SECRET_KEY"])
        self.assertNotEqual(first.config["SECRET_KEY"], second.config["SECRET_KEY"])
        self.assertEqual(first.config["PROVENETHIC_EMAIL_MODE"], "auto")
        self.assertFalse(first.config["PROVENETHIC_SKIP_EMAIL_VERIFICATION"])

    def test_demo_signup_skips_verification_and_enters_dashboard(self):
        database = new_database_path()
        try:
            app = create_app({
                "TESTING": True,
                "DATABASE": str(database),
                "SECRET_KEY": "test-secret",
                "PROVENETHIC_SKIP_EMAIL_VERIFICATION": True,
            })
            client = app.test_client()
            signup = client.get("/signup")
            csrf_token = CSRF.search(signup.get_data(as_text=True)).group(1)
            response = client.post("/signup", data={
                "email": "demo-skip@example.test",
                "password": "PhotographerPass123!",
                "role": "photographer",
                "csrf_token": csrf_token,
            })
            self.assertEqual(response.status_code, 302)
            self.assertIn("dashboard/photographer", response.headers["Location"])
            self.assertEqual(client.get(response.headers["Location"]).status_code, 200)
            with closing(sqlite3.connect(database)) as db:
                verified_at = db.execute("SELECT email_verified_at FROM users WHERE email='demo-skip@example.test'").fetchone()[0]
                challenges = db.execute("SELECT COUNT(*) FROM email_challenges WHERE email='demo-skip@example.test'").fetchone()[0]
            self.assertTrue(verified_at)
            self.assertEqual(challenges, 0)
        finally:
            remove_database(database)

    def test_initializer_creates_schema_and_optionally_seeds_idempotently(self):
        project_root = Path(__file__).resolve().parents[1]
        database = new_database_path()
        try:
            env = os.environ.copy()
            env["PROVENETHIC_ENV"] = "development"
            env.pop("PROVENETHIC_SECRET_KEY", None)
            env["PROVENETHIC_DATABASE"] = str(database)
            for _ in range(2):
                result = subprocess.run(
                    [sys.executable, str(project_root / "init_db.py"), "--seed-demo"],
                    cwd=project_root,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with closing(sqlite3.connect(database)) as db:
                users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                projects = db.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
                kinds = {row[0] for row in db.execute("SELECT DISTINCT opportunity_type FROM projects")}
            self.assertEqual(users, 4)
            self.assertEqual(projects, 4)
            self.assertEqual(kinds, {"project", "internship", "volunteer"})
        finally:
            remove_database(database)

    def test_pythonanywhere_wsgi_exports_application_without_starting_server(self):
        import wsgi

        self.assertTrue(callable(wsgi.application))
        self.assertFalse(wsgi.application.config["DEBUG"])


if __name__ == "__main__":
    unittest.main()
