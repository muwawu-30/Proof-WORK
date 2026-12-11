"""Application entry point and authentication routes for ProVenEthic."""

from __future__ import annotations

import hmac
import math
import os
import secrets
import sqlite3
import shutil
import ssl
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps
from pathlib import Path

import click
from flask import Flask, abort, flash, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.utils import secure_filename
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_db, init_db


PUBLIC_ROLES = {"photographer", "business"}


def valid_image_upload(upload) -> bool:
    """Check both the filename extension and image signature before saving."""
    safe_name = secure_filename(upload.filename or "")
    extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    expected_types = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}
    if extension not in expected_types or upload.mimetype != expected_types[extension]:
        return False
    header = upload.stream.read(12)
    upload.stream.seek(0)
    return (
        (extension in {"jpg", "jpeg"} and header.startswith(b"\xff\xd8\xff"))
        or (extension == "png" and header.startswith(b"\x89PNG\r\n\x1a\n"))
        or (extension == "gif" and header[:6] in {b"GIF87a", b"GIF89a"})
        or (extension == "webp" and header[:4] == b"RIFF" and header[8:12] == b"WEBP")
    )


def create_app(test_config: dict | None = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    # Continue accepting existing local configuration during the brand change.
    legacy_secret_key = os.environ.get("PROOFWORK_SECRET_KEY")
    legacy_email_mode = os.environ.get("PROOFWORK_EMAIL_MODE", "auto")
    app.config.from_mapping(
        BRAND_NAME="ProVenEthic",
        DATABASE=str(Path(app.instance_path) / "provenethic.sqlite3"),
        SECRET_KEY=os.environ.get("PROVENETHIC_SECRET_KEY") or legacy_secret_key or "dev-only-change-me",
        MAX_CONTENT_LENGTH=32 * 1024 * 1024,
        PROVENETHIC_EMAIL_MODE=os.environ.get("PROVENETHIC_EMAIL_MODE", legacy_email_mode).strip().lower(),
        SMTP_HOST=os.environ.get("SMTP_HOST", "").strip(),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        SMTP_FROM_EMAIL=os.environ.get("SMTP_FROM_EMAIL", "").strip(),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").lower() in {"1", "true", "yes", "on"},
    )
    uses_default_database = not test_config or "DATABASE" not in test_config
    if test_config:
        app.config.update(test_config)
    # Preserve local accounts and project history when upgrading the old DB name.
    database_path = Path(app.config["DATABASE"])
    legacy_database_path = database_path.with_name("proofwork.sqlite3")
    if uses_default_database and not database_path.exists() and legacy_database_path.exists():
        shutil.copy2(legacy_database_path, database_path)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    Path(app.instance_path, "uploads").mkdir(parents=True, exist_ok=True)
    init_db(app.config["DATABASE"])

    def csrf_token() -> str:
        token = session.get("_csrf_token")
        if token is None:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["brand_name"] = app.config["BRAND_NAME"]

    def issue_email_code(db: sqlite3.Connection, user_id: int | None, email: str, purpose: str) -> str | None:
        recent = db.execute(
            "SELECT COUNT(*) FROM email_challenges WHERE email=? AND purpose=? AND created_at >= datetime('now', '-60 seconds')",
            (email, purpose),
        ).fetchone()[0]
        daily = db.execute(
            "SELECT COUNT(*) FROM email_challenges WHERE email=? AND purpose=? AND created_at >= datetime('now', '-1 day')",
            (email, purpose),
        ).fetchone()[0]
        if recent or daily >= 10:
            return None
        now = datetime.now(timezone.utc)
        code = f"{secrets.randbelow(1_000_000):06d}"
        db.execute(
            "UPDATE email_challenges SET used_at=? WHERE email=? AND purpose=? AND used_at IS NULL",
            (now.isoformat(timespec="seconds"), email, purpose),
        )
        db.execute(
            "INSERT INTO email_challenges (user_id, email, purpose, code_hash, expires_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, email, purpose, generate_password_hash(code), (now + timedelta(minutes=10)).isoformat(timespec="seconds")),
        )
        return code

    def deliver_email_code(email: str, purpose: str, code: str) -> None:
        mode = app.config["PROVENETHIC_EMAIL_MODE"]
        if mode not in {"auto", "console", "smtp"}:
            raise RuntimeError("PROVENETHIC_EMAIL_MODE must be auto, console, or smtp")
        host = app.config["SMTP_HOST"]
        from_email = app.config["SMTP_FROM_EMAIL"]
        smtp_configured = any((host, from_email, app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"]))
        if mode == "console" or (mode == "auto" and not smtp_configured):
            print(f"[{app.config['BRAND_NAME']} {purpose}] to={email} code={code} (expires in 10 minutes)", flush=True)
            return
        if not host or not from_email:
            raise RuntimeError("SMTP_HOST and SMTP_FROM_EMAIL are required when SMTP delivery is enabled")
        if bool(app.config["SMTP_USERNAME"]) != bool(app.config["SMTP_PASSWORD"]):
            raise RuntimeError("Set both SMTP_USERNAME and SMTP_PASSWORD, or leave both blank")
        message = EmailMessage()
        message["Subject"] = f"Verify your {app.config['BRAND_NAME']} email" if purpose == "verify_email" else f"Reset your {app.config['BRAND_NAME']} password"
        message["From"] = from_email
        message["To"] = email
        action = "verify your email address" if purpose == "verify_email" else "reset your password"
        message.set_content(
            f"Your {app.config['BRAND_NAME']} code to {action} is {code}.\n\n"
            f"Enter this code on {app.config['BRAND_NAME']} within 10 minutes. It can only be used once. "
            "If you did not request this code, you can ignore this email."
        )
        context = ssl.create_default_context()
        with smtplib.SMTP(host, app.config["SMTP_PORT"], timeout=20) as client:
            if app.config["SMTP_USE_TLS"]:
                client.starttls(context=context)
            if app.config["SMTP_USERNAME"]:
                client.login(app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"])
            client.send_message(message)

    def check_email_code(db: sqlite3.Connection, email: str, purpose: str, code: str):
        challenge = db.execute(
            "SELECT * FROM email_challenges WHERE email=? AND purpose=? AND used_at IS NULL "
            "AND attempts_remaining>0 ORDER BY id DESC LIMIT 1",
            (email, purpose),
        ).fetchone()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if challenge is None:
            return None
        if challenge["expires_at"] <= now:
            db.execute("UPDATE email_challenges SET used_at=?, attempts_remaining=0 WHERE id=?", (now, challenge["id"]))
            return None
        if not check_password_hash(challenge["code_hash"], code):
            db.execute("UPDATE email_challenges SET attempts_remaining=attempts_remaining-1 WHERE id=?", (challenge["id"],))
            return None
        db.execute("UPDATE email_challenges SET used_at=? WHERE id=?", (now, challenge["id"]))
        return challenge

    @app.before_request
    def check_csrf() -> None:
        if request.method == "POST":
            expected = session.get("_csrf_token", "")
            supplied = request.form.get("csrf_token", "")
            if not expected or not supplied or not hmac.compare_digest(expected, supplied):
                abort(400, description="Your form session expired. Please reload the page and try again.")

    @app.get("/")
    def home() -> str:
        return render_template("index.html")

    @app.get("/about")
    def about() -> str:
        return render_template("about.html")

    @app.route("/signup", methods=["GET", "POST"])
    def signup() -> str:
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            role = request.form.get("role", "")
            business_name = request.form.get("business_name", "").strip()
            if not email or "@" not in email:
                flash("Enter a valid email address.", "error")
            elif len(password) < 8:
                flash("Password must be at least 8 characters.", "error")
            elif role not in PUBLIC_ROLES:
                flash("Choose photographer or business to sign up.", "error")
            elif role == "business" and not business_name:
                flash("Enter your business name.", "error")
            else:
                code = None
                signup_error = None
                try:
                    with get_db(app.config["DATABASE"]) as db:
                        existing = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
                        if existing and existing["email_verified_at"]:
                            signup_error = "An account with that email already exists. Log in or reset its password."
                        elif existing and existing["role"] != role:
                            signup_error = f"This unverified email is registered as a {existing['role']} account. Re-register using that account type."
                        else:
                            if existing:
                                user_id = existing["id"]
                                db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user_id))
                                if role == "business":
                                    db.execute("UPDATE business_profiles SET business_name=? WHERE user_id=?", (business_name, user_id))
                            else:
                                cursor = db.execute(
                                    "INSERT INTO users (email, password_hash, role, email_verified_at) VALUES (?, ?, ?, NULL)",
                                    (email, generate_password_hash(password), role),
                                )
                                user_id = cursor.lastrowid
                                if role == "photographer":
                                    db.execute("INSERT INTO photographer_profiles (user_id) VALUES (?)", (user_id,))
                                else:
                                    db.execute("INSERT INTO business_profiles (user_id, business_name) VALUES (?, ?)", (user_id, business_name))
                            code = issue_email_code(db, user_id, email, "verify_email")
                except sqlite3.IntegrityError:
                    flash("An account with that email already exists.", "error")
                else:
                    if signup_error:
                        flash(signup_error, "error")
                    else:
                        session["pending_verification_email"] = email
                        if code:
                            try:
                                deliver_email_code(email, "verify_email", code)
                            except Exception:
                                app.logger.exception("Unable to send verification email")
                        flash("We sent a verification code if delivery is available. Enter it below, or request another code after the resend cooldown.", "success")
                        return redirect(url_for("verify_email"))
        return render_template("signup.html")

    @app.route("/verify-email", methods=["GET", "POST"])
    def verify_email() -> str:
        email = (request.form.get("email") if request.method == "POST" else request.args.get("email")) or session.get("pending_verification_email", "")
        email = email.strip().lower()
        if request.method == "POST":
            code = request.form.get("code", "").strip()
            with get_db(app.config["DATABASE"]) as db:
                user = db.execute("SELECT id, role, email_verified_at FROM users WHERE email=?", (email,)).fetchone()
                challenge = check_email_code(db, email, "verify_email", code) if user and not user["email_verified_at"] else None
                if challenge and user:
                    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    db.execute("UPDATE users SET email_verified_at=? WHERE id=?", (now, user["id"]))
            if challenge and user:
                session.clear()
                session["user_id"] = user["id"]
                session["role"] = user["role"]
                flash(f"Email verified. Your {app.config['BRAND_NAME']} account is ready.", "success")
                destination = {"photographer": "photographer_dashboard", "business": "business_dashboard", "admin": "admin_dashboard"}[user["role"]]
                return redirect(url_for(destination))
            flash("That code is invalid, expired, or has used its allowed attempts. Request a new code and try again.", "error")
        return render_template("verify_email.html", email=email)

    @app.post("/verify-email/resend")
    def resend_verification():
        email = request.form.get("email", "").strip().lower()
        code = None
        with get_db(app.config["DATABASE"]) as db:
            user = db.execute("SELECT id, email_verified_at FROM users WHERE email=?", (email,)).fetchone()
            if user and not user["email_verified_at"]:
                code = issue_email_code(db, user["id"], email, "verify_email")
        if code:
            try:
                deliver_email_code(email, "verify_email", code)
            except Exception:
                app.logger.exception("Unable to send verification email")
        session["pending_verification_email"] = email
        flash("If this email needs verification, a new code will be sent when the resend limit allows it.", "success")
        return redirect(url_for("verify_email", email=email))

    @app.route("/login", methods=["GET", "POST"])
    def login() -> str:
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            with get_db(app.config["DATABASE"]) as db:
                user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Email or password is incorrect.", "error")
            elif not user["email_verified_at"]:
                session["pending_verification_email"] = email
                flash("Verify your email address before logging in.", "error")
                return redirect(url_for("verify_email"))
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["role"] = user["role"]
                return redirect(url_for({"photographer": "photographer_dashboard", "business": "business_dashboard", "admin": "admin_dashboard"}[user["role"]]))
        return render_template("login.html")

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password() -> str:
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            code = None
            with get_db(app.config["DATABASE"]) as db:
                user = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
                if user:
                    code = issue_email_code(db, user["id"], email, "reset_password")
            if code:
                try:
                    deliver_email_code(email, "reset_password", code)
                except Exception:
                    app.logger.exception("Unable to send password reset email")
            flash("If an account exists for that email, a password reset code will be sent when delivery is available.", "success")
            return redirect(url_for("reset_password"))
        return render_template("forgot_password.html")

    @app.route("/reset-password", methods=["GET", "POST"])
    def reset_password() -> str:
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            code = request.form.get("code", "").strip()
            password = request.form.get("password", "")
            confirmation = request.form.get("confirm_password", "")
            if len(password) < 8 or password != confirmation:
                flash("Use a password with at least 8 characters and make both password fields match.", "error")
            else:
                with get_db(app.config["DATABASE"]) as db:
                    challenge = check_email_code(db, email, "reset_password", code)
                    if challenge:
                        user = db.execute("SELECT id FROM users WHERE id=? AND email=?", (challenge["user_id"], email)).fetchone()
                        if user:
                            db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user["id"]))
                            db.execute("UPDATE email_challenges SET used_at=? WHERE email=? AND purpose='reset_password' AND used_at IS NULL", (datetime.now(timezone.utc).isoformat(timespec="seconds"), email))
                if challenge and user:
                    flash("Your password has been changed. Log in with the new password.", "success")
                    return redirect(url_for("login"))
                flash("The email and code do not match a valid, unused reset request, or the code has expired.", "error")
        return render_template("reset_password.html", email=request.form.get("email", ""))

    @app.post("/logout")
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("home"))

    def dashboard(role: str, title: str) -> str:
        if session.get("user_id") is None or session.get("role") != role:
            return redirect(url_for("login"))
        with get_db(app.config["DATABASE"]) as db:
            user_id = session["user_id"]
            if role == "photographer":
                profile = db.execute("SELECT * FROM photographer_profiles WHERE user_id = ?", (user_id,)).fetchone()
                projects = db.execute(
                    "SELECT p.*, b.business_name FROM projects p JOIN business_profiles b ON b.id=p.business_id "
                    "WHERE p.status='open' ORDER BY p.created_at DESC LIMIT 5"
                ).fetchall()
                applications = db.execute(
                    "SELECT a.*, p.title, p.status AS project_status FROM applications a "
                    "JOIN projects p ON p.id=a.project_id WHERE a.photographer_id=? ORDER BY a.created_at DESC LIMIT 5",
                    (profile["id"],),
                ).fetchall()
                ratings = db.execute(
                    "SELECT AVG(r.performance_score) AS score, COUNT(*) AS total FROM project_reviews r "
                    "WHERE r.reviewee_id=? AND r.reviewer_id IN (SELECT user_id FROM business_profiles)", (user_id,)
                ).fetchone()
                assessment = db.execute("SELECT * FROM assessments WHERE photographer_id=? ORDER BY assessed_at DESC LIMIT 1", (profile["id"],)).fetchone()
                context = {"profile": profile, "projects": projects, "applications": applications, "ratings": ratings, "assessment": assessment}
            elif role == "business":
                profile = db.execute("SELECT * FROM business_profiles WHERE user_id = ?", (user_id,)).fetchone()
                projects = db.execute(
                    "SELECT p.*, (SELECT COUNT(*) FROM applications a WHERE a.project_id=p.id) AS application_count "
                    "FROM projects p WHERE p.business_id=? ORDER BY p.created_at DESC LIMIT 8", (profile["id"],)
                ).fetchall()
                context = {"profile": profile, "projects": projects}
            else:
                pending = db.execute(
                    "SELECT ph.id, ph.full_name, u.email FROM photographer_profiles ph "
                    "JOIN users u ON u.id=ph.user_id WHERE u.email_verified_at IS NOT NULL AND NOT EXISTS "
                    "(SELECT 1 FROM assessments a WHERE a.photographer_id=ph.id) ORDER BY ph.created_at"
                ).fetchall()
                context = {"pending_profiles": pending}
        return render_template("dashboard.html", title=title, role=role, **context)

    @app.get("/dashboard/photographer")
    def photographer_dashboard() -> str:
        return dashboard("photographer", "Photographer dashboard")

    @app.get("/dashboard/business")
    def business_dashboard() -> str:
        return dashboard("business", "Business dashboard")

    @app.get("/dashboard/admin")
    def admin_dashboard() -> str:
        return dashboard("admin", "Admin dashboard")

    def role_required(role: str):
        def decorate(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if session.get("user_id") is None:
                    return redirect(url_for("login"))
                if session.get("role") != role:
                    abort(403)
                return view(*args, **kwargs)
            return wrapped
        return decorate

    @app.get("/uploads/<path:filename>")
    def uploaded_file(filename: str):
        return send_from_directory(Path(app.instance_path, "uploads"), filename)

    @app.route("/profile", methods=["GET", "POST"])
    def profile():
        role = session.get("role")
        if role not in PUBLIC_ROLES or session.get("user_id") is None:
            return redirect(url_for("login"))
        with get_db(app.config["DATABASE"]) as db:
            if role == "photographer":
                row = db.execute("SELECT * FROM photographer_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
                if request.method == "POST":
                    fields = tuple(request.form.get(key, "").strip() for key in ("full_name", "location", "bio", "specialties", "experience"))
                    if not fields[0]:
                        flash("Enter your name to save your profile.", "error")
                    else:
                        profile_image = row["profile_image"]
                        upload = request.files.get("profile_image")
                        if upload and upload.filename:
                            safe_name = secure_filename(upload.filename)
                            extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
                            if not valid_image_upload(upload):
                                flash("Choose a JPG, PNG, WEBP, or GIF profile image.", "error")
                                return render_template("profile.html", role=role, profile=row)
                            stored_name = f"{secrets.token_hex(16)}.{extension}"
                            upload.save(Path(app.instance_path, "uploads", stored_name))
                            profile_image = url_for("uploaded_file", filename=stored_name)
                        db.execute("UPDATE photographer_profiles SET full_name=?, location=?, bio=?, specialties=?, experience=?, profile_image=? WHERE id=?", (*fields, profile_image, row["id"]))
                        flash("Your professional profile has been saved.", "success")
                        return redirect(url_for("profile"))
                return render_template("profile.html", role=role, profile=row)
            row = db.execute("SELECT * FROM business_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
            if request.method == "POST":
                name = request.form.get("business_name", "").strip()
                if not name:
                    flash("Enter your business name.", "error")
                else:
                    db.execute("UPDATE business_profiles SET business_name=?, description=?, location=? WHERE id=?", (name, request.form.get("description", "").strip(), request.form.get("location", "").strip(), row["id"]))
                    flash("Your business profile has been saved.", "success")
                    return redirect(url_for("profile"))
            return render_template("profile.html", role=role, profile=row)

    @app.route("/portfolio", methods=["GET", "POST"])
    @role_required("photographer")
    def portfolio():
        with get_db(app.config["DATABASE"]) as db:
            profile_row = db.execute("SELECT id FROM photographer_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
            if request.method == "POST":
                upload = request.files.get("image")
                title = request.form.get("title", "").strip()
                allowed = {"jpg", "jpeg", "png", "webp", "gif"}
                if not title or not upload or not upload.filename:
                    flash("Add a title and choose an image.", "error")
                else:
                    safe_name = secure_filename(upload.filename)
                    extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
                    if not valid_image_upload(upload):
                        flash("Choose a JPG, PNG, WEBP, or GIF image.", "error")
                    else:
                        stored_name = f"{secrets.token_hex(16)}.{extension}"
                        upload.save(Path(app.instance_path, "uploads", stored_name))
                        db.execute("INSERT INTO portfolio_items (photographer_id, image_url, caption, title, description) VALUES (?, ?, ?, ?, ?)", (profile_row["id"], url_for("uploaded_file", filename=stored_name), title, request.form.get("description", "").strip(), request.form.get("description", "").strip()))
                        flash("Portfolio work added.", "success")
                        return redirect(url_for("portfolio"))
            items = db.execute("SELECT * FROM portfolio_items WHERE photographer_id=? ORDER BY created_at DESC", (profile_row["id"],)).fetchall()
        return render_template("portfolio.html", items=items)

    @app.post("/portfolio/<int:item_id>/delete")
    @role_required("photographer")
    def delete_portfolio_item(item_id: int):
        with get_db(app.config["DATABASE"]) as db:
            db.execute("DELETE FROM portfolio_items WHERE id=? AND photographer_id=(SELECT id FROM photographer_profiles WHERE user_id=?)", (item_id, session["user_id"]))
        flash("Portfolio item removed.", "success")
        return redirect(url_for("portfolio"))

    @app.route("/photographers")
    @role_required("business")
    def photographers():
        query = request.args.get("q", "").strip()
        with get_db(app.config["DATABASE"]) as db:
            people = db.execute(
                "SELECT ph.*, u.id AS account_id, u.email, "
                "(SELECT AVG(r.performance_score) FROM project_reviews r JOIN users ru ON ru.id=r.reviewer_id "
                "JOIN business_profiles rb ON rb.user_id=ru.id WHERE r.reviewee_id=u.id) AS performance_rating, "
                "(SELECT COUNT(*) FROM project_reviews r JOIN users ru ON ru.id=r.reviewer_id "
                "JOIN business_profiles rb ON rb.user_id=ru.id WHERE r.reviewee_id=u.id) AS completed_reviews "
                ", (SELECT a.skill_score FROM assessments a WHERE a.photographer_id=ph.id ORDER BY a.assessed_at DESC LIMIT 1) AS skill_rating "
                "FROM photographer_profiles ph JOIN users u ON u.id=ph.user_id "
                "WHERE (?='' OR ph.full_name LIKE ? OR ph.location LIKE ? OR ph.specialties LIKE ?) ORDER BY ph.full_name",
                (query, f"%{query}%", f"%{query}%", f"%{query}%"),
            ).fetchall()
            portfolios = {p["id"]: db.execute("SELECT * FROM portfolio_items WHERE photographer_id=? ORDER BY created_at DESC LIMIT 4", (p["id"],)).fetchall() for p in people}
        return render_template("photographers.html", people=people, portfolios=portfolios, query=query)

    @app.get("/photographers/<int:photographer_id>")
    @role_required("business")
    def photographer_detail(photographer_id: int):
        with get_db(app.config["DATABASE"]) as db:
            person = db.execute("SELECT ph.*, u.email, u.id AS account_id, (SELECT a.skill_score FROM assessments a WHERE a.photographer_id=ph.id ORDER BY a.assessed_at DESC LIMIT 1) AS skill_rating FROM photographer_profiles ph JOIN users u ON u.id=ph.user_id WHERE ph.id=?", (photographer_id,)).fetchone()
            if not person:
                abort(404)
            items = db.execute("SELECT * FROM portfolio_items WHERE photographer_id=? ORDER BY created_at DESC", (photographer_id,)).fetchall()
            assessments = db.execute("SELECT * FROM assessments WHERE photographer_id=? ORDER BY assessed_at DESC", (photographer_id,)).fetchall()
            performance = db.execute("SELECT AVG(performance_score) AS score FROM project_reviews WHERE reviewee_id=? AND reviewer_id IN (SELECT user_id FROM business_profiles)", (person["account_id"],)).fetchone()["score"]
            reviews = db.execute("SELECT r.*, p.title FROM project_reviews r JOIN projects p ON p.id=r.project_id WHERE r.reviewee_id=? AND r.reviewer_id IN (SELECT user_id FROM business_profiles) ORDER BY r.created_at DESC", (person["account_id"],)).fetchall()
            work_history = db.execute(
                "SELECT p.title, p.opportunity_type, p.location, p.created_at, s.submission_note, "
                "b.business_name, r.performance_score, r.comment FROM projects p "
                "JOIN applications a ON a.project_id=p.id AND a.status='accepted' "
                "JOIN photographer_profiles ph ON ph.id=a.photographer_id "
                "JOIN business_profiles b ON b.id=p.business_id "
                "JOIN project_submissions s ON s.project_id=p.id "
                "LEFT JOIN project_reviews r ON r.project_id=p.id AND r.reviewee_id=? "
                "AND r.reviewer_id=b.user_id WHERE ph.id=? AND p.status='completed' ORDER BY p.created_at DESC",
                (person["account_id"], photographer_id),
            ).fetchall()
        return render_template("photographer_detail.html", person=person, items=items, assessments=assessments, reviews=reviews, performance=performance, work_history=work_history)

    @app.route("/assessments", methods=["GET", "POST"])
    @role_required("admin")
    def assessments():
        with get_db(app.config["DATABASE"]) as db:
            if request.method == "POST":
                try:
                    photographer_id = int(request.form.get("photographer_id", ""))
                    level = request.form.get("recommended_skill_level", "")
                    skill_score = float(request.form.get("skill_score", ""))
                    components = [request.form.get(key, "").strip() for key in ("portfolio_review_result", "practical_task_result", "mentor_interview_result")]
                    if level not in {"beginner", "intermediate", "advanced"} or not math.isfinite(skill_score) or not 1 <= skill_score <= 5 or not all(components):
                        raise ValueError
                except ValueError:
                    abort(400)
                exists = db.execute("SELECT 1 FROM photographer_profiles WHERE id=?", (photographer_id,)).fetchone()
                if not exists:
                    abort(404)
                db.execute("INSERT INTO assessments (photographer_id, reviewer_id, portfolio_review_result, practical_task_result, mentor_interview_result, skill_score, recommended_skill_level, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (photographer_id, session["user_id"], request.form.get("portfolio_review_result", "").strip(), request.form.get("practical_task_result", "").strip(), request.form.get("mentor_interview_result", "").strip(), skill_score, level, request.form.get("notes", "").strip()))
                db.execute("UPDATE photographer_profiles SET skill_level=? WHERE id=?", (level, photographer_id))
                flash("Assessment recorded and skill level updated.", "success")
                return redirect(url_for("assessments"))
            candidates = db.execute("SELECT ph.*, u.email FROM photographer_profiles ph JOIN users u ON u.id=ph.user_id ORDER BY ph.full_name").fetchall()
            records = db.execute("SELECT a.*, ph.full_name, u.email FROM assessments a JOIN photographer_profiles ph ON ph.id=a.photographer_id JOIN users u ON u.id=ph.user_id ORDER BY a.assessed_at DESC").fetchall()
        return render_template("assessments.html", candidates=candidates, records=records)

    @app.route("/projects")
    @role_required("photographer")
    def browse_projects():
        q = request.args.get("q", "").strip()
        location = request.args.get("location", "").strip()
        shoot_type = request.args.get("shoot_type", "").strip()
        opportunity_type = request.args.get("opportunity_type", "").strip()
        deadline_before = request.args.get("deadline_before", "").strip()
        if opportunity_type not in {"", "internship", "volunteer", "project"}:
            opportunity_type = ""
        with get_db(app.config["DATABASE"]) as db:
            projects = db.execute(
                "SELECT p.*, b.business_name, b.description AS business_description, "
                "(SELECT COUNT(*) FROM applications a WHERE a.project_id=p.id) AS application_count "
                "FROM projects p JOIN business_profiles b ON b.id=p.business_id WHERE p.status='open' "
                "AND (?='' OR p.title LIKE ? OR p.description LIKE ? OR p.shoot_type LIKE ?) "
                "AND (?='' OR p.location LIKE ?) AND (?='' OR p.shoot_type=?) "
                "AND (?='' OR p.opportunity_type=?) "
                "AND (?='' OR p.deadline<=?) ORDER BY p.created_at DESC",
                (q, f"%{q}%", f"%{q}%", f"%{q}%", location, f"%{location}%", shoot_type, shoot_type, opportunity_type, opportunity_type, deadline_before, deadline_before),
            ).fetchall()
            shoot_types = [row["shoot_type"] for row in db.execute("SELECT DISTINCT shoot_type FROM projects WHERE status='open' ORDER BY shoot_type")]
        return render_template("projects.html", projects=projects, query=q, location=location, shoot_type=shoot_type, shoot_types=shoot_types, opportunity_type=opportunity_type, deadline_before=deadline_before)

    @app.route("/projects/new", methods=["GET", "POST"])
    @role_required("business")
    def post_project():
        with get_db(app.config["DATABASE"]) as db:
            profile_row = db.execute("SELECT id, location FROM business_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
            if request.method == "POST":
                title = request.form.get("title", "").strip()
                opportunity_type = request.form.get("opportunity_type", "project").strip()
                shoot_type = request.form.get("shoot_type", "").strip()
                description = request.form.get("description", "").strip()
                deadline = request.form.get("deadline", "").strip()
                budget_text = request.form.get("budget_amount", "").strip()
                try:
                    budget = float(budget_text) if budget_text else None
                    if budget is not None and (not math.isfinite(budget) or budget < 0):
                        raise ValueError
                except ValueError:
                    flash("Enter a valid non-negative budget.", "error")
                else:
                    if opportunity_type not in {"internship", "volunteer", "project"}:
                        flash("Choose an internship, volunteer opportunity, or project.", "error")
                    elif not title or not shoot_type or not description:
                        flash("Add a title, photography type, and project description.", "error")
                    else:
                        db.execute("INSERT INTO projects (business_id, title, opportunity_type, description, deliverables, instructions, shoot_type, location, deadline, budget_amount) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (profile_row["id"], title, opportunity_type, description, request.form.get("deliverables", "").strip(), request.form.get("instructions", "").strip(), shoot_type, request.form.get("location", "").strip() or profile_row["location"], deadline or None, budget))
                        flash("Project posted. Photographers can now apply.", "success")
                        return redirect(url_for("business_dashboard"))
        return render_template("project_form.html", project=None)

    @app.get("/projects/<int:project_id>")
    def project_detail(project_id: int):
        if session.get("role") not in PUBLIC_ROLES:
            return redirect(url_for("login"))
        with get_db(app.config["DATABASE"]) as db:
            project_row = db.execute("SELECT p.*, b.business_name, b.location AS business_location FROM projects p JOIN business_profiles b ON b.id=p.business_id WHERE p.id=?", (project_id,)).fetchone()
            if not project_row:
                abort(404)
            own_business = False
            application = None
            if session["role"] == "business":
                owner = db.execute("SELECT id FROM business_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
                own_business = owner and owner["id"] == project_row["business_id"]
                if not own_business:
                    abort(403)
            else:
                prof = db.execute("SELECT id FROM photographer_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
                application = db.execute("SELECT * FROM applications WHERE project_id=? AND photographer_id=?", (project_id, prof["id"])).fetchone()
                if project_row["status"] != "open" and application is None:
                    abort(404)
            applicants = db.execute("SELECT a.*, ph.full_name, ph.location, ph.specialties, ph.skill_level, ph.profile_image, ph.id AS profile_id, a.status AS application_status, u.id AS account_id, (SELECT AVG(r.performance_score) FROM project_reviews r WHERE r.reviewee_id=u.id AND r.reviewer_id IN (SELECT user_id FROM business_profiles)) AS performance_rating, (SELECT s.skill_score FROM assessments s WHERE s.photographer_id=ph.id ORDER BY s.assessed_at DESC LIMIT 1) AS skill_rating FROM applications a JOIN photographer_profiles ph ON ph.id=a.photographer_id JOIN users u ON u.id=ph.user_id WHERE a.project_id=? ORDER BY a.created_at", (project_id,)).fetchall() if own_business else []
            applicant_portfolios = {person["profile_id"]: db.execute("SELECT * FROM portfolio_items WHERE photographer_id=? ORDER BY created_at DESC LIMIT 2", (person["profile_id"],)).fetchall() for person in applicants}
            submission = db.execute("SELECT * FROM project_submissions WHERE project_id=?", (project_id,)).fetchone() if own_business else None
            submission_items = db.execute("SELECT * FROM submission_items WHERE submission_id=? ORDER BY created_at", (submission["id"],)).fetchall() if submission else []
        return render_template("project_detail.html", project=project_row, own_business=own_business, application=application, applicants=applicants, applicant_portfolios=applicant_portfolios, submission=submission, submission_items=submission_items)

    @app.route("/projects/<int:project_id>/apply", methods=["POST"])
    @role_required("photographer")
    def apply_project(project_id: int):
        with get_db(app.config["DATABASE"]) as db:
            project_row = db.execute("SELECT status FROM projects WHERE id=?", (project_id,)).fetchone()
            person = db.execute("SELECT id FROM photographer_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
            if not project_row or project_row["status"] != "open":
                abort(404)
            try:
                db.execute("INSERT INTO applications (project_id, photographer_id, message) VALUES (?, ?, ?)", (project_id, person["id"], request.form.get("message", "").strip()))
            except sqlite3.IntegrityError:
                flash("You have already applied to this project.", "error")
            else:
                flash("Your application has been sent.", "success")
        return redirect(url_for("project_detail", project_id=project_id))

    @app.post("/applications/<int:application_id>/select")
    @role_required("business")
    def select_applicant(application_id: int):
        with get_db(app.config["DATABASE"]) as db:
            application = db.execute("SELECT a.*, p.business_id, p.id AS project_id, p.status AS project_status FROM applications a JOIN projects p ON p.id=a.project_id JOIN business_profiles b ON b.id=p.business_id WHERE a.id=? AND b.user_id=?", (application_id, session["user_id"])).fetchone()
            if not application or application["project_status"] != "open" or application["status"] != "pending":
                abort(404)
            amount_text = request.form.get("agreed_amount", "").strip()
            try:
                agreed_amount = float(amount_text) if amount_text else None
                if agreed_amount is not None and (not math.isfinite(agreed_amount) or agreed_amount < 0):
                    raise ValueError
            except ValueError:
                flash("Enter a valid non-negative agreed payment.", "error")
                return redirect(url_for("project_detail", project_id=application["project_id"]))
            db.execute("UPDATE applications SET status=CASE WHEN id=? THEN 'accepted' ELSE 'rejected' END, agreed_amount=CASE WHEN id=? THEN ? ELSE agreed_amount END WHERE project_id=? AND status='pending'", (application_id, application_id, agreed_amount, application["project_id"]))
            db.execute("UPDATE projects SET status='in_progress' WHERE id=?", (application["project_id"],))
        flash("Photographer selected. Other pending applications were closed.", "success")
        return redirect(url_for("project_detail", project_id=application["project_id"]))

    @app.post("/applications/<int:application_id>/decline")
    @role_required("business")
    def decline_applicant(application_id: int):
        with get_db(app.config["DATABASE"]) as db:
            application = db.execute(
                "SELECT a.project_id FROM applications a JOIN projects p ON p.id=a.project_id "
                "JOIN business_profiles b ON b.id=p.business_id "
                "WHERE a.id=? AND b.user_id=? AND a.status='pending' AND p.status='open'",
                (application_id, session["user_id"]),
            ).fetchone()
            if not application:
                abort(404)
            db.execute("UPDATE applications SET status='rejected' WHERE id=?", (application_id,))
        flash("Application declined.", "success")
        return redirect(url_for("project_detail", project_id=application["project_id"]))

    @app.post("/applications/<int:application_id>/payment")
    @role_required("business")
    def record_payment(application_id: int):
        with get_db(app.config["DATABASE"]) as db:
            application = db.execute(
                "SELECT a.id, a.project_id, a.agreed_amount, p.status FROM applications a "
                "JOIN projects p ON p.id=a.project_id JOIN business_profiles b ON b.id=p.business_id "
                "WHERE a.id=? AND b.user_id=? AND a.status='accepted'",
                (application_id, session["user_id"]),
            ).fetchone()
            if not application or application["status"] != "completed":
                abort(403)
            amount_text = request.form.get("agreed_amount", "").strip()
            try:
                amount = float(amount_text) if amount_text else application["agreed_amount"]
                if amount is not None and (not math.isfinite(amount) or amount < 0):
                    raise ValueError
            except ValueError:
                flash("Enter a valid non-negative payment amount.", "error")
                return redirect(url_for("project_detail", project_id=application["project_id"]))
            if request.form.get("payment_status") != "paid":
                abort(400)
            db.execute("UPDATE applications SET agreed_amount=?, payment_status='paid', paid_date=date('now') WHERE id=?", (amount, application_id))
        flash("Manual payment record saved.", "success")
        return redirect(url_for("project_detail", project_id=application["project_id"]))

    @app.route("/projects/<int:project_id>/submit", methods=["GET", "POST"])
    @role_required("photographer")
    def submit_work(project_id: int):
        with get_db(app.config["DATABASE"]) as db:
            accepted = db.execute("SELECT a.id FROM applications a JOIN photographer_profiles ph ON ph.id=a.photographer_id WHERE a.project_id=? AND ph.user_id=? AND a.status='accepted'", (project_id, session["user_id"])).fetchone()
            project_row = db.execute("SELECT * FROM projects WHERE id=? AND status='in_progress'", (project_id,)).fetchone()
            if not accepted or not project_row:
                abort(403)
            if request.method == "POST":
                note = request.form.get("submission_note", "").strip()
                uploads = [item for item in request.files.getlist("images") if item and item.filename]
                allowed = {"jpg", "jpeg", "png", "webp", "gif"}
                invalid = [item for item in uploads if not valid_image_upload(item)]
                if not note or not uploads:
                    flash("Add a delivery note and at least one image of the completed work.", "error")
                elif invalid:
                    flash("All submission files must be JPG, PNG, WEBP, or GIF images.", "error")
                else:
                    db.execute("INSERT INTO project_submissions (project_id, photographer_id, submission_note) VALUES (?, (SELECT id FROM photographer_profiles WHERE user_id=?), ?) ON CONFLICT(project_id) DO UPDATE SET submission_note=excluded.submission_note, submitted_at=CURRENT_TIMESTAMP", (project_id, session["user_id"], note))
                    submission_row = db.execute("SELECT id FROM project_submissions WHERE project_id=?", (project_id,)).fetchone()
                    db.execute("DELETE FROM submission_items WHERE submission_id=?", (submission_row["id"],))
                    for upload in uploads:
                        safe_name = secure_filename(upload.filename)
                        extension = safe_name.rsplit(".", 1)[-1].lower()
                        stored_name = f"{secrets.token_hex(16)}.{extension}"
                        upload.save(Path(app.instance_path, "uploads", stored_name))
                        db.execute("INSERT INTO submission_items (submission_id, image_url, caption) VALUES (?, ?, ?)", (submission_row["id"], url_for("uploaded_file", filename=stored_name), safe_name.rsplit(".", 1)[0]))
                    flash("Your work submission has been sent to the business.", "success")
                    return redirect(url_for("project_detail", project_id=project_id))
        return render_template("submission_form.html", project=project_row)

    @app.route("/projects/<int:project_id>/complete", methods=["POST"])
    @role_required("business")
    def complete_project(project_id: int):
        with get_db(app.config["DATABASE"]) as db:
            project_row = db.execute("SELECT p.id FROM projects p JOIN business_profiles b ON b.id=p.business_id WHERE p.id=? AND b.user_id=? AND p.status='in_progress'", (project_id, session["user_id"])).fetchone()
            submission = db.execute("SELECT 1 FROM project_submissions WHERE project_id=?", (project_id,)).fetchone()
            if not project_row or not submission:
                abort(400, description="The selected photographer must submit work before completion.")
            db.execute("UPDATE projects SET status='completed' WHERE id=?", (project_id,))
        flash("Project completed. You can now leave feedback.", "success")
        return redirect(url_for("review_project", project_id=project_id))

    @app.route("/projects/<int:project_id>/review", methods=["GET", "POST"])
    def review_project(project_id: int):
        if session.get("role") not in PUBLIC_ROLES:
            return redirect(url_for("login"))
        with get_db(app.config["DATABASE"]) as db:
            project_row = db.execute("SELECT p.*, b.user_id AS business_user_id, b.business_name, a.photographer_id, ph.user_id AS photographer_user_id, ph.full_name FROM projects p JOIN business_profiles b ON b.id=p.business_id JOIN applications a ON a.project_id=p.id AND a.status='accepted' JOIN photographer_profiles ph ON ph.id=a.photographer_id WHERE p.id=? AND p.status='completed'", (project_id,)).fetchone()
            if not project_row:
                abort(404)
            if session["user_id"] not in (project_row["business_user_id"], project_row["photographer_user_id"]):
                abort(403)
            reviewee_id = project_row["photographer_user_id"] if session["user_id"] == project_row["business_user_id"] else project_row["business_user_id"]
            if request.method == "POST":
                try:
                    score = int(request.form.get("performance_score", ""))
                    if score not in range(1, 6):
                        raise ValueError
                except ValueError:
                    flash("Choose a performance rating from 1 to 5.", "error")
                else:
                    try:
                        db.execute("INSERT INTO project_reviews (project_id, reviewer_id, reviewee_id, performance_score, comment) VALUES (?, ?, ?, ?, ?)", (project_id, session["user_id"], reviewee_id, score, request.form.get("comment", "").strip()))
                    except sqlite3.IntegrityError:
                        flash("You have already submitted feedback for this project.", "error")
                    else:
                        flash("Feedback recorded.", "success")
                        return redirect(url_for("history"))
            existing = db.execute("SELECT 1 FROM project_reviews WHERE project_id=? AND reviewer_id=?", (project_id, session["user_id"])).fetchone()
        return render_template("review_form.html", project=project_row, existing=existing, counterpart="photographer" if session["user_id"] == project_row["business_user_id"] else "business")

    @app.get("/history")
    def history():
        if session.get("user_id") is None or session.get("role") not in PUBLIC_ROLES:
            return redirect(url_for("login"))
        with get_db(app.config["DATABASE"]) as db:
            if session["role"] == "photographer":
                completed = db.execute("SELECT p.*, b.business_name, s.submission_note FROM projects p JOIN business_profiles b ON b.id=p.business_id JOIN applications a ON a.project_id=p.id AND a.status='accepted' JOIN photographer_profiles ph ON ph.id=a.photographer_id LEFT JOIN project_submissions s ON s.project_id=p.id WHERE ph.user_id=? AND p.status='completed' ORDER BY p.created_at DESC", (session["user_id"],)).fetchall()
                perf = db.execute("SELECT AVG(performance_score) AS score, COUNT(*) AS total FROM project_reviews WHERE reviewee_id=? AND reviewer_id IN (SELECT user_id FROM business_profiles)", (session["user_id"],)).fetchone()
                reviews = db.execute("SELECT r.*, p.title, b.business_name AS reviewer_name FROM project_reviews r JOIN projects p ON p.id=r.project_id JOIN business_profiles b ON b.user_id=r.reviewer_id WHERE r.reviewee_id=? ORDER BY r.created_at DESC", (session["user_id"],)).fetchall()
            else:
                completed = db.execute("SELECT p.*, ph.full_name, s.submission_note FROM projects p JOIN business_profiles b ON b.id=p.business_id JOIN applications a ON a.project_id=p.id AND a.status='accepted' JOIN photographer_profiles ph ON ph.id=a.photographer_id LEFT JOIN project_submissions s ON s.project_id=p.id WHERE b.user_id=? AND p.status='completed' ORDER BY p.created_at DESC", (session["user_id"],)).fetchall()
                perf = None
                reviews = db.execute("SELECT r.*, p.title, ph.full_name AS reviewer_name FROM project_reviews r JOIN projects p ON p.id=r.project_id JOIN photographer_profiles ph ON ph.user_id=r.reviewer_id WHERE r.reviewee_id=? ORDER BY r.created_at DESC", (session["user_id"],)).fetchall()
            reviews_by_project = {}
            for review in reviews:
                reviews_by_project.setdefault(review["project_id"], []).append(review)
        return render_template("history.html", projects=completed, performance=perf, reviews_by_project=reviews_by_project)

    @app.cli.command("seed-demo")
    def seed_demo() -> None:
        """Add a small, repeatable set of ProVenEthic demo accounts and work."""
        demo_users = [
            ("demo.photographer@provenethic.test", "photographer"),
            ("demo.second@provenethic.test", "photographer"),
            ("demo.retailer@provenethic.test", "business"),
            ("demo.fashion@provenethic.test", "business"),
        ]
        with get_db(app.config["DATABASE"]) as db:
            for email, role in demo_users:
                db.execute(
                    "INSERT OR IGNORE INTO users (email, password_hash, role, email_verified_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
                    (email, generate_password_hash("DemoPass123!"), role),
                )
            photographer_ids = []
            for email, name, location, specialties in (
                (demo_users[0][0], "Amina Nansubuga", "Kampala", "Product, fashion editorial"),
                (demo_users[1][0], "Brian Okello", "Entebbe", "Lookbooks, studio lighting"),
            ):
                user_id = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]
                db.execute(
                    "INSERT OR IGNORE INTO photographer_profiles (user_id, full_name, location, bio, specialties, experience) VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, name, location, f"Emerging fashion photographer based in {location} with a focus on collaborative client work.", specialties, "2 years"),
                )
                photographer_ids.append(db.execute("SELECT id FROM photographer_profiles WHERE user_id=?", (user_id,)).fetchone()["id"])
            business_ids = []
            for email, name, location, description in (
                (demo_users[2][0], "Umoja Apparel", "Kampala", "Independent Kampala fashion label creating contemporary everyday wear."),
                (demo_users[3][0], "Nile Thread Studio", "Entebbe", "Small fashion retailer featuring Ugandan designers and accessories."),
            ):
                user_id = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]
                db.execute(
                    "INSERT OR IGNORE INTO business_profiles (user_id, business_name, location, description) VALUES (?, ?, ?, ?)",
                    (user_id, name, location, description),
                )
                business_ids.append(db.execute("SELECT id FROM business_profiles WHERE user_id=?", (user_id,)).fetchone()["id"])

            for photographer_id, title, url, description in (
                (photographer_ids[0], "Autumn fabric study", f"{app.static_url_path}/demo-fabric.svg", "Natural light and texture study for locally made garments."),
                (photographer_ids[1], "Studio essentials", f"{app.static_url_path}/demo-studio.svg", "Clean product frames for a small accessories collection."),
            ):
                db.execute(
                    "INSERT INTO portfolio_items (photographer_id, image_url, caption, title, description) SELECT ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM portfolio_items WHERE photographer_id=? AND title=?)",
                    (photographer_id, url, description, title, description, photographer_id, title),
                )

            projects = [
                (business_ids[0], "New collection product photography", "project", "Photograph 18 pieces for our new-season online catalogue. Please include clean front, detail, and styled frames.", "Product photography", "Kampala", 250000),
                (business_ids[1], "Fashion shoot internship", "internship", "Assist our photographer on two weekend fashion shoots and learn styling, lighting, and image selection.", "Fashion editorial", "Entebbe", 0),
                (business_ids[0], "Community fashion day", "volunteer", "Help document a community showcase for young local designers. The retailer will provide transport and lunch.", "Event photography", "Kampala", 0),
            ]
            project_ids = []
            for business_id, title, kind, description, shoot_type, location, budget in projects:
                db.execute(
                    "INSERT INTO projects (business_id, title, opportunity_type, description, shoot_type, location, budget_amount) "
                    "SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM projects WHERE business_id=? AND title=?)",
                    (business_id, title, kind, description, shoot_type, location, budget, business_id, title),
                )
                project_ids.append(db.execute("SELECT id FROM projects WHERE business_id=? AND title=?", (business_id, title)).fetchone()["id"])

            completed_title = "Umoja accessories catalogue"
            db.execute(
                "INSERT INTO projects (business_id, title, opportunity_type, description, shoot_type, location, budget_amount, status, created_at) "
                "SELECT ?, ?, 'project', ?, 'Product photography', 'Kampala', 180000, 'completed', datetime('now', '-12 days') "
                "WHERE NOT EXISTS (SELECT 1 FROM projects WHERE business_id=? AND title=?)",
                (business_ids[0], completed_title, "Photographed a small accessories collection for the retailer's online catalogue.", business_ids[0], completed_title),
            )
            completed_id = db.execute("SELECT id FROM projects WHERE business_id=? AND title=?", (business_ids[0], completed_title)).fetchone()["id"]
            db.execute("INSERT OR IGNORE INTO applications (project_id, photographer_id, message, status, agreed_amount, payment_status, paid_date) VALUES (?, ?, 'I can deliver clean product images with careful attention to material and color.', 'accepted', 180000, 'paid', date('now', '-2 days'))", (completed_id, photographer_ids[0]))
            db.execute("INSERT OR IGNORE INTO project_submissions (project_id, photographer_id, submission_note) VALUES (?, ?, 'Delivered a retouched set of catalogue and detail photographs for the completed accessories collection.')", (completed_id, photographer_ids[0]))
            submission_id = db.execute("SELECT id FROM project_submissions WHERE project_id=?", (completed_id,)).fetchone()["id"]
            db.execute("INSERT INTO submission_items (submission_id, image_url, caption) SELECT ?, ?, 'Catalogue sample' WHERE NOT EXISTS (SELECT 1 FROM submission_items WHERE submission_id=?)", (submission_id, f"{app.static_url_path}/demo-fabric.svg", submission_id))
            photographer_user = db.execute("SELECT user_id FROM photographer_profiles WHERE id=?", (photographer_ids[0],)).fetchone()["user_id"]
            business_user = db.execute("SELECT user_id FROM business_profiles WHERE id=?", (business_ids[0],)).fetchone()["user_id"]
            db.execute("INSERT OR IGNORE INTO project_reviews (project_id, reviewer_id, reviewee_id, performance_score, comment) VALUES (?, ?, ?, 5, 'Thoughtful, reliable work and clear communication throughout the shoot.')", (completed_id, business_user, photographer_user))
            db.execute("INSERT OR IGNORE INTO project_reviews (project_id, reviewer_id, reviewee_id, performance_score, comment) VALUES (?, ?, ?, 5, 'Clear brief, welcoming team, and prompt feedback on the delivered photographs.')", (completed_id, photographer_user, business_user))
        click.echo("Demo data is ready. Sign in with any demo account using password: DemoPass123!")
        click.echo("Photographer: demo.photographer@provenethic.test | Business: demo.retailer@provenethic.test")

    @app.cli.command("create-admin")
    @click.option("--email", prompt=True, help="Email address for the admin account")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def create_admin(email: str, password: str) -> None:
        """Create an admin account from the terminal."""
        email = email.strip().lower()
        if not email or "@" not in email:
            raise click.ClickException("Enter a valid email address.")
        if len(password) < 8:
            raise click.ClickException("Password must be at least 8 characters.")
        try:
            with get_db(app.config["DATABASE"]) as db:
                db.execute(
                    "INSERT INTO users (email, password_hash, role, email_verified_at) "
                    "VALUES (?, ?, 'admin', ?)",
                    (email, generate_password_hash(password), datetime.now(timezone.utc).isoformat(timespec="seconds")),
                )
        except sqlite3.IntegrityError as error:
            raise click.ClickException("An account with that email already exists.") from error
        click.echo(f"Admin account created for {email}.")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
