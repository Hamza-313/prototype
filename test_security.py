"""Security configuration tests: secret key, CSRF, cookies, headers."""

import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "DATABASE": os.path.join(self.tmp.name, "test.db"),
            "UPLOAD_FOLDER": os.path.join(self.tmp.name, "uploads"),
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_production_refuses_to_start_without_secret_key(self):
        config = {k: v for k, v in self.config.items() if k != "SECRET_KEY"}
        with mock.patch.dict(os.environ, {"FLASK_ENV": "production"}, clear=False):
            os.environ.pop("SECRET_KEY", None)
            with self.assertRaises(RuntimeError):
                create_app(config)

    def test_secret_key_comes_from_environment(self):
        config = {k: v for k, v in self.config.items() if k != "SECRET_KEY"}
        with mock.patch.dict(os.environ, {"SECRET_KEY": "env-secret-123"}, clear=False):
            app = create_app(config)
        self.assertEqual(app.config["SECRET_KEY"], "env-secret-123")

    def test_csrf_blocks_state_changing_requests_without_token(self):
        app = create_app(self.config)  # CSRF enabled by default
        client = app.test_client()

        blocked = client.post("/api/datasets/sample")
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("refresh", blocked.get_json()["error"].lower())

        page = client.get("/").get_data(as_text=True)
        token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
        allowed = client.post("/api/datasets/sample", headers={"X-CSRFToken": token})
        self.assertEqual(allowed.status_code, 201)

    def test_secure_cookie_settings_and_security_headers(self):
        with mock.patch.dict(os.environ, {"FLASK_ENV": "production"}, clear=False):
            app = create_app(self.config)
        self.assertTrue(app.config["SESSION_COOKIE_SECURE"])
        self.assertTrue(app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(app.config["SESSION_COOKIE_SAMESITE"], "Lax")

        response = app.test_client().get("/api/health")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertIn("Content-Security-Policy", response.headers)
        self.assertIn("Strict-Transport-Security", response.headers)


if __name__ == "__main__":
    unittest.main()
