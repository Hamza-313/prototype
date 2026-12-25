"""API tests using Flask's test client (run: python -m unittest)."""

import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app

CSV = b"name,email,city,age\nAli,ali@example.com,Lahore,28\nSara,bad-email, lahore,\nAli,ali@example.com,Lahore,28\n"


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "DATABASE": os.path.join(self.tmp.name, "test.db"),
            "UPLOAD_FOLDER": os.path.join(self.tmp.name, "uploads"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def upload(self, data=CSV, filename="people.csv"):
        return self.client.post(
            "/api/datasets",
            data={"file": (io.BytesIO(data), filename)},
            content_type="multipart/form-data",
        )

    def test_upload_assess_clean_download_flow(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201)
        payload = response.get_json()
        dataset_id = payload["dataset"]["id"]
        self.assertEqual(payload["summary"]["rows"], 3)
        self.assertIn("overall", payload["score"])
        self.assertTrue(payload["recommendations"])

        ids = [r["id"] for r in payload["recommendations"]]
        clean = self.client.post(f"/api/datasets/{dataset_id}/clean",
                                 json={"operation_ids": ids})
        self.assertEqual(clean.status_code, 200)
        self.assertTrue(clean.get_json()["cleaning"]["operations_applied"])

        csv_download = self.client.get(f"/api/datasets/{dataset_id}/download/cleaned.csv")
        self.assertEqual(csv_download.status_code, 200)
        self.assertIn(b"Ali", csv_download.data)

        xlsx_download = self.client.get(f"/api/datasets/{dataset_id}/download/cleaned.xlsx")
        self.assertEqual(xlsx_download.status_code, 200)

        report = self.client.get(f"/api/datasets/{dataset_id}/download/report.pdf")
        self.assertEqual(report.status_code, 200)
        self.assertTrue(report.data.startswith(b"%PDF"))

        # Guests can use everything, but history is only saved after login.
        history = self.client.get("/api/history").get_json()
        self.assertTrue(history["guest"])
        self.assertEqual(history["datasets"], [])

    def test_sample_dataset(self):
        response = self.client.post("/api/datasets/sample")
        self.assertEqual(response.status_code, 201)
        self.assertGreater(response.get_json()["summary"]["rows"], 10)

    def test_rejects_unsupported_and_empty_files(self):
        self.assertEqual(self.upload(b"hello", "notes.txt").status_code, 400)
        self.assertEqual(self.upload(b"a,b\n", "empty.csv").status_code, 400)
        self.assertEqual(self.client.post("/api/datasets", data={}).status_code, 400)

    def test_clean_requires_selection_and_known_dataset(self):
        dataset_id = self.upload().get_json()["dataset"]["id"]
        self.assertEqual(
            self.client.post(f"/api/datasets/{dataset_id}/clean", json={}).status_code, 400)
        self.assertEqual(self.client.get("/api/datasets/nope").status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/datasets/{dataset_id}/download/cleaned.csv").status_code, 409)


if __name__ == "__main__":
    unittest.main()
