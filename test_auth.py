"""Optional-login tests: guest use, saved history, ownership (python -m unittest)."""

import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app

CSV = b"name,city,age\nAli,Lahore,28\nSara, lahore,\n"


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.tmp.name, "test.db"),
            "UPLOAD_FOLDER": os.path.join(self.tmp.name, "uploads"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def upload(self, client=None):
        return (client or self.client).post(
            "/api/datasets",
            data={"file": (io.BytesIO(CSV), "people.csv")},
            content_type="multipart/form-data",
        )

    def register(self, client=None, email="hamza@example.com", password="password123"):
        return (client or self.client).post("/api/auth/register", json={
            "name": "Hamza", "email": email, "password": password,
        })

    def test_guest_can_use_app_but_history_is_not_saved(self):
        self.assertEqual(self.upload().status_code, 201)
        history = self.client.get("/api/history").get_json()
        self.assertTrue(history["guest"])
        self.assertEqual(history["datasets"], [])
        self.assertIsNone(self.client.get("/api/auth/me").get_json()["user"])

    def test_login_saves_history_and_claims_guest_work(self):
        dataset_id = self.upload().get_json()["dataset"]["id"]
        response = self.register()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["claimed_datasets"], 1)

        history = self.client.get("/api/history").get_json()
        self.assertFalse(history["guest"])
        self.assertEqual([d["id"] for d in history["datasets"]], [dataset_id])

        # New uploads while logged in are saved automatically.
        self.upload()
        self.assertEqual(len(self.client.get("/api/history").get_json()["datasets"]), 2)

    def test_login_logout_and_wrong_password(self):
        self.register()
        self.client.post("/api/auth/logout")
        self.assertIsNone(self.client.get("/api/auth/me").get_json()["user"])

        bad = self.client.post("/api/auth/login", json={
            "email": "hamza@example.com", "password": "wrong-password"})
        self.assertEqual(bad.status_code, 401)

        good = self.client.post("/api/auth/login", json={
            "email": "hamza@example.com", "password": "password123"})
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.get_json()["user"]["name"], "Hamza")

    def test_registration_validation_and_duplicate_email(self):
        self.assertEqual(self.register(password="short").status_code, 400)
        self.assertEqual(self.register(email="not-an-email").status_code, 400)
        self.assertEqual(self.register().status_code, 201)
        other = self.app.test_client()
        self.assertEqual(self.register(client=other).status_code, 409)

    def test_saved_dataset_is_private_to_its_owner(self):
        dataset_id = self.upload().get_json()["dataset"]["id"]
        self.register()  # claims the guest dataset

        stranger = self.app.test_client()
        self.assertEqual(stranger.get(f"/api/datasets/{dataset_id}").status_code, 404)
        self.assertEqual(
            stranger.get(f"/api/datasets/{dataset_id}/download/report.pdf").status_code, 404)
        self.assertEqual(self.client.get(f"/api/datasets/{dataset_id}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
