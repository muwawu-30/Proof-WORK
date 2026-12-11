from __future__ import annotations

import io
import re
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app


CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


class MarketplaceFlowTests(unittest.TestCase):
    def setUp(self):
        self.database = Path(__file__).resolve().parents[1] / "instance" / f"flow-{uuid4().hex}.sqlite3"
        self.app = create_app({"TESTING": True, "DATABASE": str(self.database), "SECRET_KEY": "flow-test-secret"})
        self.business = self.app.test_client()
        self.photographer = self.app.test_client()
        self.second_photographer = self.app.test_client()
        self.business_id = self._create_user("retailer@example.test", "business", "Umoja Test Store")
        self.photographer_id = self._create_user("camera@example.test", "photographer")
        self.second_photographer_id = self._create_user("camera-two@example.test", "photographer")

    def tearDown(self):
        for suffix in ("", "-journal", "-shm", "-wal"):
            Path(f"{self.database}{suffix}").unlink(missing_ok=True)

    def _create_user(self, email, role, business_name=None):
        db = sqlite3.connect(self.database)
        try:
            cursor = db.execute(
                "INSERT INTO users (email,password_hash,role,email_verified_at) VALUES (?,?,?,CURRENT_TIMESTAMP)",
                (email, generate_password_hash("DemoPass123!"), role),
            )
            if role == "business":
                db.execute("INSERT INTO business_profiles (user_id,business_name,location) VALUES (?,?,?)", (cursor.lastrowid, business_name, "Kampala"))
            elif role == "photographer":
                db.execute("INSERT INTO photographer_profiles (user_id,full_name,location) VALUES (?,?,?)", (cursor.lastrowid, "Amina Test", "Kampala"))
            db.commit()
            return cursor.lastrowid
        finally:
            db.close()

    def _csrf(self, client, path):
        response = client.get(path)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        match = CSRF.search(response.get_data(as_text=True))
        self.assertIsNotNone(match)
        return match.group(1)

    def _login(self, client, email):
        response = client.post("/login", data={
            "email": email,
            "password": "DemoPass123!",
            "csrf_token": self._csrf(client, "/login"),
        })
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        return response.headers["Location"]

    def test_verified_project_lifecycle_with_work_ratings_and_manual_payment(self):
        with closing(sqlite3.connect(self.database)) as db:
            account = db.execute("SELECT email,password_hash,email_verified_at FROM users WHERE email='retailer@example.test'").fetchone()
        self.assertEqual(account[0], "retailer@example.test")
        self.assertTrue(check_password_hash(account[1], "DemoPass123!"))
        self.assertTrue(account[2])
        self.assertIn("dashboard/business", self._login(self.business, "retailer@example.test"))
        self.assertIn("dashboard/photographer", self._login(self.photographer, "camera@example.test"))
        self.assertIn("dashboard/photographer", self._login(self.second_photographer, "camera-two@example.test"))
        profile_saved = self.photographer.post("/profile", data={
            "full_name": "Amina Nansubuga", "location": "Kampala", "bio": "Emerging fashion photographer.",
            "specialties": "Product photography", "experience": "Two years", "csrf_token": self._csrf(self.photographer, "/profile"),
        })
        self.assertEqual(profile_saved.status_code, 302)
        portfolio = self.photographer.post("/portfolio", data={
            "title": "Local textile collection", "description": "Natural light product study.",
            "image": (io.BytesIO(bytes.fromhex("89504e470d0a1a0a0000000d49484452")), "textile.png", "image/png"),
            "csrf_token": self._csrf(self.photographer, "/portfolio"),
        }, content_type="multipart/form-data")
        self.assertEqual(portfolio.status_code, 302)
        with closing(sqlite3.connect(self.database)) as db:
            photographer_profile_id = db.execute("SELECT id FROM photographer_profiles WHERE user_id=?", (self.photographer_id,)).fetchone()[0]
        self.assertEqual(self.business.get(f"/photographers/{photographer_profile_id}").status_code, 200)

        profile = self.business.post("/profile", data={
            "business_name": "Umoja Test Store", "location": "Kampala", "description": "Independent fashion retailer.",
            "csrf_token": self._csrf(self.business, "/profile"),
        })
        self.assertEqual(profile.status_code, 302)
        created = self.business.post("/projects/new", data={
            "title": "Lookbook photography", "opportunity_type": "internship", "shoot_type": "Fashion editorial",
            "description": "Photograph our new collection for the online shop.", "deliverables": "12 edited images",
            "location": "Kampala", "budget_amount": "150000", "csrf_token": self._csrf(self.business, "/projects/new"),
        })
        self.assertEqual(created.status_code, 302)
        with closing(sqlite3.connect(self.database)) as db:
            project_id = db.execute("SELECT id FROM projects WHERE title='Lookbook photography'").fetchone()[0]

        filtered = self.photographer.get("/projects?q=Lookbook&location=Kampala&shoot_type=Fashion+editorial&opportunity_type=internship")
        self.assertEqual(filtered.status_code, 200)
        self.assertIn("Lookbook photography", filtered.get_data(as_text=True))
        detail_url = f"/projects/{project_id}"
        self.assertEqual(self.photographer.get(detail_url).status_code, 200)
        applied = self.photographer.post(f"{detail_url}/apply", data={
            "message": "I have experience with studio lookbooks and product detail images.",
            "csrf_token": self._csrf(self.photographer, detail_url),
        })
        self.assertEqual(applied.status_code, 302)
        second_applied = self.second_photographer.post(f"{detail_url}/apply", data={
            "message": "I can support the retailer's lookbook and catalogue photography needs.",
            "csrf_token": self._csrf(self.second_photographer, detail_url),
        })
        self.assertEqual(second_applied.status_code, 302)

        detail = self.business.get(detail_url)
        self.assertIn("Amina Nansubuga", detail.get_data(as_text=True))
        with closing(sqlite3.connect(self.database)) as db:
            application_id = db.execute("SELECT id FROM applications WHERE project_id=?", (project_id,)).fetchone()[0]
            declined_application_id = db.execute("SELECT id FROM applications WHERE project_id=? AND photographer_id=(SELECT id FROM photographer_profiles WHERE user_id=?)", (project_id, self.second_photographer_id)).fetchone()[0]
        declined = self.business.post(f"/applications/{declined_application_id}/decline", data={
            "csrf_token": self._csrf(self.business, detail_url),
        })
        self.assertEqual(declined.status_code, 302)
        selected = self.business.post(f"/applications/{application_id}/select", data={
            "agreed_amount": "160000", "csrf_token": self._csrf(self.business, detail_url),
        })
        self.assertEqual(selected.status_code, 302)
        accepted_detail = self.photographer.get(detail_url)
        self.assertIn("Accepted", accepted_detail.get_data(as_text=True))

        delivered = self.photographer.post(f"{detail_url}/submit", data={
            "submission_note": "Delivered a retouched catalogue set and alternate crop options.",
            "images": (io.BytesIO(bytes.fromhex("89504e470d0a1a0a0000000d49484452")), "catalogue.png", "image/png"),
            "csrf_token": self._csrf(self.photographer, f"{detail_url}/submit"),
        }, content_type="multipart/form-data")
        self.assertEqual(delivered.status_code, 302)
        complete = self.business.post(f"{detail_url}/complete", data={"csrf_token": self._csrf(self.business, detail_url)})
        self.assertEqual(complete.status_code, 302)

        for client, score in ((self.business, "5"), (self.photographer, "4")):
            review = client.post(f"{detail_url}/review", data={
                "performance_score": score, "comment": "Clear communication and a professional project.",
                "csrf_token": self._csrf(client, f"{detail_url}/review"),
            })
            self.assertEqual(review.status_code, 302)

        payment = self.business.post(f"/applications/{application_id}/payment", data={
            "agreed_amount": "160000", "payment_status": "paid", "csrf_token": self._csrf(self.business, detail_url),
        })
        self.assertEqual(payment.status_code, 302)
        paid_detail = self.photographer.get(detail_url).get_data(as_text=True)
        self.assertIn("Payment: UGX 160000 · Paid", paid_detail)
        history = self.photographer.get("/history")
        self.assertIn("Lookbook photography", history.get_data(as_text=True))
        self.assertIn("5.0 / 5", history.get_data(as_text=True))

        with closing(sqlite3.connect(self.database)) as db:
            status, amount, paid_date = db.execute("SELECT payment_status, agreed_amount, paid_date FROM applications WHERE id=?", (application_id,)).fetchone()
            review_count = db.execute("SELECT COUNT(*) FROM project_reviews WHERE project_id=?", (project_id,)).fetchone()[0]
        self.assertEqual((status, amount), ("paid", 160000))
        self.assertTrue(paid_date)
        self.assertEqual(review_count, 2)

        mentor_id = self._create_user("mentor@example.test", "admin")
        mentor = self.app.test_client()
        with mentor.session_transaction() as session:
            session["user_id"] = mentor_id
            session["role"] = "admin"
        assessment = mentor.post("/assessments", data={
            "photographer_id": str(photographer_profile_id), "recommended_skill_level": "intermediate", "skill_score": "4.2",
            "portfolio_review_result": "Strong attention to product styling.", "practical_task_result": "Completed a clean product set.",
            "mentor_interview_result": "Explained the studio workflow clearly.", "notes": "Ready for more client briefs.",
            "csrf_token": self._csrf(mentor, "/assessments"),
        })
        self.assertEqual(assessment.status_code, 302)
        public_profile = self.business.get(f"/photographers/{photographer_profile_id}")
        self.assertIn("Verified work history", public_profile.get_data(as_text=True))
        self.assertIn("Strong attention to product styling", public_profile.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
