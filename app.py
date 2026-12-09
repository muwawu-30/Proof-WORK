"""Application entry point and authentication routes for Proof Work."""

from __future__ import annotations

import hmac
import math
import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import Flask, abort, flash, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.utils import secure_filename
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_db, init_db


PUBLIC_ROLES = {"photographer", "business"}


def create_app(test_config: dict | None = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path) / "proofwork.sqlite3"),
        SECRET_KEY=os.environ.get("PROOFWORK_SECRET_KEY") or "dev-only-change-me",
        MAX_CONTENT_LENGTH=32 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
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
                try:
                    with get_db(app.config["DATABASE"]) as db:
                        cursor = db.execute(
                            "INSERT INTO users (email, password_hash, role) VALUES (?, ?, ?)",
                            (email, generate_password_hash(password), role),
                        )
                        user_id = cursor.lastrowid
                        if role == "photographer":
                            db.execute("INSERT INTO photographer_profiles (user_id) VALUES (?)", (user_id,))
                        else:
                            db.execute(
                                "INSERT INTO business_profiles (user_id, business_name) VALUES (?, ?)",
                                (user_id, business_name),
                            )
                except sqlite3.IntegrityError:
                    flash("An account with that email already exists.", "error")
                else:
                    flash("Account created. You can now log in.", "success")
                    return redirect(url_for("login"))
        return render_template("signup.html")

    @app.route("/login", methods=["GET", "POST"])
    def login() -> str:
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            with get_db(app.config["DATABASE"]) as db:
                user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Email or password is incorrect.", "error")
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["role"] = user["role"]
                destination = {"photographer": "photographer_dashboard", "business": "business_dashboard", "admin": "admin_dashboard"}[user["role"]]
                return redirect(url_for(destination))
        return render_template("login.html")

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
                    "JOIN users u ON u.id=ph.user_id WHERE NOT EXISTS "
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
                            if extension not in {"jpg", "jpeg", "png", "webp", "gif"} or not upload.mimetype.startswith("image/"):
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
                    if extension not in allowed or not upload.mimetype.startswith("image/"):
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
        return render_template("photographer_detail.html", person=person, items=items, assessments=assessments, reviews=reviews, performance=performance)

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
                db.execute("UPDATE photographer_profiles SET skill_level=?, approval_status='approved' WHERE id=?", (level, photographer_id))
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
        deadline_before = request.args.get("deadline_before", "").strip()
        with get_db(app.config["DATABASE"]) as db:
            projects = db.execute(
                "SELECT p.*, b.business_name, b.description AS business_description, "
                "(SELECT COUNT(*) FROM applications a WHERE a.project_id=p.id) AS application_count "
                "FROM projects p JOIN business_profiles b ON b.id=p.business_id WHERE p.status='open' "
                "AND (?='' OR p.title LIKE ? OR p.description LIKE ? OR p.shoot_type LIKE ?) "
                "AND (?='' OR p.location LIKE ?) AND (?='' OR p.shoot_type=?) "
                "AND (?='' OR p.deadline<=?) ORDER BY p.created_at DESC",
                (q, f"%{q}%", f"%{q}%", f"%{q}%", location, f"%{location}%", shoot_type, shoot_type, deadline_before, deadline_before),
            ).fetchall()
            shoot_types = [row["shoot_type"] for row in db.execute("SELECT DISTINCT shoot_type FROM projects WHERE status='open' ORDER BY shoot_type")]
        return render_template("projects.html", projects=projects, query=q, location=location, shoot_type=shoot_type, shoot_types=shoot_types, deadline_before=deadline_before)

    @app.route("/projects/new", methods=["GET", "POST"])
    @role_required("business")
    def post_project():
        with get_db(app.config["DATABASE"]) as db:
            profile_row = db.execute("SELECT id, location FROM business_profiles WHERE user_id=?", (session["user_id"],)).fetchone()
            if request.method == "POST":
                title = request.form.get("title", "").strip()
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
                    if not title or not shoot_type or not description:
                        flash("Add a title, photography type, and project description.", "error")
                    else:
                        db.execute("INSERT INTO projects (business_id, title, description, deliverables, instructions, shoot_type, location, deadline, budget_amount) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (profile_row["id"], title, description, request.form.get("deliverables", "").strip(), request.form.get("instructions", "").strip(), shoot_type, request.form.get("location", "").strip() or profile_row["location"], deadline or None, budget))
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
            db.execute("UPDATE applications SET status=CASE WHEN id=? THEN 'accepted' ELSE 'rejected' END WHERE project_id=? AND status='pending'", (application_id, application["project_id"]))
            db.execute("UPDATE projects SET status='in_progress' WHERE id=?", (application["project_id"],))
        flash("Photographer selected. Other pending applications were closed.", "success")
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
                invalid = [item for item in uploads if "." not in secure_filename(item.filename) or secure_filename(item.filename).rsplit(".", 1)[-1].lower() not in allowed or not item.mimetype.startswith("image/")]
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
                    "INSERT INTO users (email, password_hash, role) VALUES (?, ?, 'admin')",
                    (email, generate_password_hash(password)),
                )
        except sqlite3.IntegrityError as error:
            raise click.ClickException("An account with that email already exists.") from error
        click.echo(f"Admin account created for {email}.")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
