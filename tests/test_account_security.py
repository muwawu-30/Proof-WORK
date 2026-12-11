from __future__ import annotations

import io
import re
import sqlite3
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import check_password_hash

from app import create_app
from database import init_db


TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
CODE_RE = re.compile(r"code=(\d{6})")


@contextmanager
def open_sqlite(path):
    connection = sqlite3.connect(path)
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


class AccountSecurityTests(unittest.TestCase):
    def setUp(self):
        temp_root = Path(__file__).resolve().parents[1] / "instance"
        temp_root.mkdir(parents=True, exist_ok=True)
        self.database = temp_root / f"test-account-{uuid4().hex}.sqlite3"
        self.extra_databases = []
        self.app = create_app({
            "TESTING": True,
            "DATABASE": str(self.database),
            "SECRET_KEY": "test-secret-key",
            "PROVENETHIC_EMAIL_MODE": "auto",
            "SMTP_HOST": "",
            "SMTP_USERNAME": "",
            "SMTP_PASSWORD": "",
            "SMTP_FROM_EMAIL": "",
        })
        self.client = self.app.test_client()

    def tearDown(self):
        for path in [self.database, *self.extra_databases]:
            for suffix in ("", "-journal", "-shm", "-wal"):
                Path(f"{path}{suffix}").unlink(missing_ok=True)

    def csrf(self, client, path):
        response = client.get(path)
        match = TOKEN_RE.search(response.get_data(as_text=True))
        self.assertIsNotNone(match, f"No CSRF token found on {path}")
        return match.group(1)

    def signup_and_get_code(self, email="person@example.test", role="photographer"):
        token = self.csrf(self.client, "/signup")
        output = io.StringIO()
        fields = {"email": email, "password": "FirstPass123", "role": role}
        if role == "business":
            fields["business_name"] = "Sample Retailer"
        with redirect_stdout(output):
            response = self.client.post("/signup", data={**fields, "csrf_token": token})
        self.assertEqual(response.status_code, 302)
        match = CODE_RE.search(output.getvalue())
        self.assertIsNotNone(match, "Console email mode should print a demo code")
        return match.group(1)

    def verify_code(self, email, code):
        token = self.csrf(self.client, "/verify-email")
        return self.client.post("/verify-email", data={"email": email, "code": code, "csrf_token": token})

    def test_verified_signup_goes_straight_to_dashboard(self):
        email = "photographer@example.test"
        code = self.signup_and_get_code(email)
        with open_sqlite(self.database) as db:
            user = db.execute("SELECT id, email_verified_at FROM users WHERE email=?", (email,)).fetchone()
            challenge = db.execute("SELECT code_hash, expires_at, attempts_remaining FROM email_challenges WHERE email=?", (email,)).fetchone()
        self.assertIsNone(user[1])
        self.assertNotEqual(challenge[0], code)
        self.assertEqual(challenge[2], 5)

        response = self.verify_code(email, code)
        self.assertEqual(response.status_code, 302)
        self.assertIn("dashboard/photographer", response.headers["Location"])
        dashboard = self.client.get(response.headers["Location"])
        self.assertIn("Your next opportunity starts here", dashboard.get_data(as_text=True))
        self.assertEqual(self.client.get("/projects").status_code, 200)

    def test_verified_business_can_post_projects_without_approval(self):
        email = "ready-business@example.test"
        code = self.signup_and_get_code(email, "business")
        response = self.verify_code(email, code)
        self.assertIn("dashboard/business", response.headers["Location"])
        self.assertEqual(self.client.get("/projects/new").status_code, 200)

    def test_code_attempt_limit_and_unverified_reregistration(self):
        email = "retry@example.test"
        code = self.signup_and_get_code(email)
        token = self.csrf(self.client, "/verify-email")
        wrong_code = "000000" if code != "000000" else "999999"
        for _ in range(5):
            response = self.client.post("/verify-email", data={"email": email, "code": wrong_code, "csrf_token": token})
            self.assertEqual(response.status_code, 200)
        response = self.client.post("/verify-email", data={"email": email, "code": code, "csrf_token": token})
        self.assertEqual(response.status_code, 200)
        with open_sqlite(self.database) as db:
            self.assertEqual(db.execute("SELECT attempts_remaining FROM email_challenges WHERE email=? ORDER BY id DESC LIMIT 1", (email,)).fetchone()[0], 0)

        # Re-registering the still-unverified address updates the credentials.
        signup_token = self.csrf(self.client, "/signup")
        self.client.post("/signup", data={"email": email, "password": "SecondPass123", "role": "photographer", "csrf_token": signup_token})
        with open_sqlite(self.database) as db:
            password_hash, verified = db.execute("SELECT password_hash, email_verified_at FROM users WHERE email=?", (email,)).fetchone()
        self.assertTrue(check_password_hash(password_hash, "SecondPass123"))
        self.assertIsNone(verified)
        with open_sqlite(self.database) as db:
            db.execute("UPDATE email_challenges SET created_at=datetime('now','-61 seconds'), attempts_remaining=5 WHERE email=? AND purpose='verify_email'", (email,))
        output = io.StringIO()
        with redirect_stdout(output):
            resent = self.client.post("/verify-email/resend", data={"email": email, "csrf_token": token})
        self.assertEqual(resent.status_code, 302)
        resent_code = CODE_RE.search(output.getvalue()).group(1)
        self.assertEqual(self.verify_code(email, resent_code).status_code, 302)

    def test_expired_verification_code_is_rejected(self):
        email = "expired@example.test"
        code = self.signup_and_get_code(email)
        with open_sqlite(self.database) as db:
            db.execute("UPDATE email_challenges SET expires_at='2000-01-01T00:00:00+00:00' WHERE email=?", (email,))
        self.assertEqual(self.verify_code(email, code).status_code, 200)
        with open_sqlite(self.database) as db:
            self.assertIsNone(db.execute("SELECT email_verified_at FROM users WHERE email=?", (email,)).fetchone()[0])

    def test_forgot_password_is_generic_and_reset_code_is_single_use(self):
        email = "reset@example.test"
        self.signup_and_get_code(email)

        request_token = self.csrf(self.client, "/forgot-password")
        unknown = self.client.post("/forgot-password", data={"email": "unknown@example.test", "csrf_token": request_token})
        known_output = io.StringIO()
        with redirect_stdout(known_output):
            known = self.client.post("/forgot-password", data={"email": email, "csrf_token": request_token})
        self.assertEqual(unknown.status_code, known.status_code)
        self.assertEqual(unknown.headers["Location"], known.headers["Location"])
        code_match = CODE_RE.search(known_output.getvalue())
        self.assertIsNotNone(code_match)
        code = code_match.group(1)
        with open_sqlite(self.database) as db:
            code_hash = db.execute("SELECT code_hash FROM email_challenges WHERE email=? AND purpose='reset_password' ORDER BY id DESC LIMIT 1", (email,)).fetchone()[0]
        self.assertNotEqual(code_hash, code)

        # Reset codes are usable even if the account has not completed email verification.
        reset_token = self.csrf(self.client, "/reset-password")
        response = self.client.post("/reset-password", data={"email": email, "code": code, "password": "UpdatedPass123", "confirm_password": "UpdatedPass123", "csrf_token": reset_token})
        self.assertEqual(response.status_code, 302)
        with open_sqlite(self.database) as db:
            password_hash = db.execute("SELECT password_hash FROM users WHERE email=?", (email,)).fetchone()[0]
        self.assertTrue(check_password_hash(password_hash, "UpdatedPass123"))
        reuse_token = self.csrf(self.client, "/reset-password")
        reused = self.client.post("/reset-password", data={"email": email, "code": code, "password": "AnotherPass123", "confirm_password": "AnotherPass123", "csrf_token": reuse_token})
        self.assertEqual(reused.status_code, 200)
        with open_sqlite(self.database) as db:
            password_hash = db.execute("SELECT password_hash FROM users WHERE email=?", (email,)).fetchone()[0]
        self.assertTrue(check_password_hash(password_hash, "UpdatedPass123"))

    def test_create_admin_is_verified_and_assessment_is_admin_only(self):
        runner = self.app.test_cli_runner()
        created = runner.invoke(args=["create-admin", "--email", "admin@example.test", "--password", "AdminPass123"], input="AdminPass123\n")
        self.assertEqual(created.exit_code, 0, created.output)
        with open_sqlite(self.database) as db:
            admin = db.execute("SELECT id, email_verified_at FROM users WHERE email='admin@example.test'").fetchone()
        self.assertIsNotNone(admin[1])
        admin_client = self.app.test_client()
        with admin_client.session_transaction() as session:
            session["user_id"] = admin[0]
            session["role"] = "admin"
        self.assertEqual(admin_client.get("/assessments").status_code, 200)

        photographer_id = self._create_verified_photographer()
        non_admin = self.app.test_client()
        with non_admin.session_transaction() as session:
            session["user_id"] = photographer_id
            session["role"] = "photographer"
        self.assertEqual(non_admin.get("/assessments").status_code, 403)

    def test_password_visibility_controls_exist_on_auth_pages(self):
        for path in ("/signup", "/login", "/reset-password"):
            response = self.client.get(path)
            self.assertIn("data-toggle-password", response.get_data(as_text=True))

    def test_smtp_mode_sends_through_configured_smtp_client(self):
        smtp_database = Path(__file__).resolve().parents[1] / "instance" / f"test-smtp-{uuid4().hex}.sqlite3"
        self.extra_databases.append(smtp_database)
        smtp_app = create_app({
            "TESTING": True,
            "DATABASE": str(smtp_database),
            "SECRET_KEY": "test-secret-key",
            "PROVENETHIC_EMAIL_MODE": "smtp",
            "SMTP_HOST": "mail.example.test",
            "SMTP_PORT": 2525,
            "SMTP_USERNAME": "mailer",
            "SMTP_PASSWORD": "secret-for-test",
            "SMTP_FROM_EMAIL": "proof@example.test",
            "SMTP_USE_TLS": True,
        })
        with open_sqlite(smtp_database) as db:
            db.execute("INSERT INTO users (email,password_hash,role,email_verified_at) VALUES ('known@example.test','unused','photographer',CURRENT_TIMESTAMP)")
        smtp_client = patch("app.smtplib.SMTP").start()
        self.addCleanup(patch.stopall)
        smtp_client.return_value.__enter__.return_value = smtp_client.return_value
        client = smtp_app.test_client()
        token = self.csrf(client, "/forgot-password")
        response = client.post("/forgot-password", data={"email": "known@example.test", "csrf_token": token})
        self.assertEqual(response.status_code, 302)
        smtp_client.assert_called_once_with("mail.example.test", 2525, timeout=20)
        smtp_client.return_value.starttls.assert_called_once()
        smtp_client.return_value.send_message.assert_called_once()

    def _user_id(self, email):
        with open_sqlite(self.database) as db:
            return db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]

    def _create_verified_photographer(self):
        with open_sqlite(self.database) as db:
            cursor = db.execute("INSERT INTO users (email, password_hash, role, email_verified_at) VALUES ('verified@example.test','x','photographer',CURRENT_TIMESTAMP)")
            db.execute("INSERT INTO photographer_profiles (user_id) VALUES (?)", (cursor.lastrowid,))
            return cursor.lastrowid


class LegacyDatabaseMigrationTests(unittest.TestCase):
    def test_existing_accounts_are_unblocked_and_legacy_approval_fields_are_removed(self):
        temp_root = Path(__file__).resolve().parents[1] / "instance"
        temp_root.mkdir(parents=True, exist_ok=True)
        path = temp_root / f"test-legacy-{uuid4().hex}.sqlite3"
        try:
            with open_sqlite(path) as db:
                db.executescript(
                    "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL COLLATE NOCASE UNIQUE, password_hash TEXT NOT NULL, role TEXT NOT NULL, email_verified_at TEXT, approval_status TEXT NOT NULL DEFAULT 'rejected' CHECK (approval_status IN ('pending','approved','rejected')), approval_note TEXT NOT NULL DEFAULT 'Old rejection note', approval_updated_at TEXT, approval_updated_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"
                    "CREATE TABLE photographer_profiles (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id), bio TEXT NOT NULL DEFAULT '', skill_level TEXT, approval_status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"
                    "INSERT INTO users (email,password_hash,role,email_verified_at) VALUES ('existing@example.test','hash','photographer',NULL);"
                    "INSERT INTO photographer_profiles (user_id) VALUES (1);"
                )
            init_db(path)
            with open_sqlite(path) as db:
                verified = db.execute("SELECT email_verified_at FROM users WHERE email='existing@example.test'").fetchone()[0]
                user_columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
                profile_columns = {row[1] for row in db.execute("PRAGMA table_info(photographer_profiles)")}
            self.assertTrue(verified)
            self.assertTrue({"approval_status", "approval_note", "approval_updated_at", "approval_updated_by"}.isdisjoint(user_columns))
            self.assertNotIn("approval_status", profile_columns)
        finally:
            for suffix in ("", "-journal", "-shm", "-wal"):
                Path(f"{path}{suffix}").unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
