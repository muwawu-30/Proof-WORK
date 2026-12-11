"""Repeatable demo accounts and sample marketplace records."""

from __future__ import annotations

from werkzeug.security import generate_password_hash

from database import get_db


def seed_demo_data(app) -> None:
    """Insert demo records without replacing existing accounts or projects."""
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
        for business_id, title, kind, description, shoot_type, location, budget in projects:
            db.execute(
                "INSERT INTO projects (business_id, title, opportunity_type, description, shoot_type, location, budget_amount) "
                "SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM projects WHERE business_id=? AND title=?)",
                (business_id, title, kind, description, shoot_type, location, budget, business_id, title),
            )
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
