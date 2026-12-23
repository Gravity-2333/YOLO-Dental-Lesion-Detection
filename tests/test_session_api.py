from fastapi.testclient import TestClient
import unittest
from src.dental_detection.api.app import create_app
from src.dental_detection.login_service import LoginService, LoginFailed, LoginRateLimited


class PasswordFixture:
    def authenticate(self, password):
        return "owner" if password == "synthetic-test-password" else None


class SessionApiTests(unittest.TestCase):
    def login_headers(self):
        pre = self.bootstrap()
        response = self.client.post("/api/v1/session/login", json={"password": "synthetic-test-password"},
            headers={**self.origin, "X-CSRF-Token": pre})
        self.assertEqual(response.status_code, 200)
        return {**self.origin, "X-CSRF-Token": response.json()["csrf_token"]}

    def test_ac19_business_write_rejects_bad_csrf(self):
        headers = self.login_headers()
        headers["X-CSRF-Token"] = "wrong"
        response = self.client.put("/api/v1/reviews/task/image/model/draft", headers=headers,
            json={"epoch": 1, "expected_draft_revision": 0, "raw_version": "raw", "boxes": []})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_invalid")

    def test_ac20_business_write_requires_lease(self):
        response = self.client.put("/api/v1/reviews/task/image/model/draft", headers=self.login_headers(),
            json={"epoch": 1, "expected_draft_revision": 0, "raw_version": "raw", "boxes": []})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "lease_conflict")

    def setUp(self):
        self.service = LoginService(PasswordFixture())
        self.client = TestClient(create_app(login_service=self.service), base_url="http://127.0.0.1:8001",
                                 raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.origin = {"Origin": "http://127.0.0.1:8001"}

    def bootstrap(self):
        response = self.client.get("/api/v1/session/bootstrap")
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    def test_ac14_login_refresh_logout_chain(self):
        pre = self.bootstrap()
        response = self.client.post("/api/v1/session/login", json={"password": "synthetic-test-password"},
                                    headers={**self.origin, "X-CSRF-Token": pre})
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=strict", response.headers["set-cookie"])
        csrf = response.json()["csrf_token"]
        self.assertEqual(self.bootstrap(), csrf)
        self.assertEqual(self.client.get("/api/v1/session").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/session/refresh", headers={**self.origin, "X-CSRF-Token": csrf}).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/session/logout", headers={**self.origin, "X-CSRF-Token": csrf}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/session").status_code, 401)

    def test_ac15_login_csrf_rejected(self):
        self.bootstrap()
        response = self.client.post("/api/v1/session/login", json={"password": "synthetic-test-password"},
                                    headers={**self.origin, "X-CSRF-Token": "wrong"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_invalid")

    def test_ac16_wrong_host_rejected(self):
        response = self.client.get("/api/v1/session/bootstrap", headers={"Host": "attacker.invalid"})
        self.assertEqual(response.status_code, 403)

    def test_ac17_cross_origin_login_rejected(self):
        csrf = self.bootstrap()
        response = self.client.post("/api/v1/session/login", json={"password": "synthetic-test-password"},
            headers={"Origin": "https://attacker.invalid", "X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 403)

    def test_ac18_source_limit_returns_retry_after(self):
        csrf = self.bootstrap()
        for _ in range(5):
            response = self.client.post("/api/v1/session/login", json={"password": "incorrect"},
                headers={**self.origin, "X-CSRF-Token": csrf})
            self.assertEqual(response.status_code, 401)
        response = self.client.post("/api/v1/session/login", json={"password": "incorrect"},
            headers={**self.origin, "X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response.headers["Retry-After"]), 0)

    def test_ul25_global_limit_across_sources(self):
        service = LoginService(PasswordFixture(), clock=lambda: 0)
        cookie, csrf = service.bootstrap()
        for index in range(30):
            with self.assertRaises(LoginFailed):
                service.login(cookie, csrf, "incorrect", f"source-{index}")
        with self.assertRaises(LoginRateLimited) as result:
            service.login(cookie, csrf, "incorrect", "new-source")
        self.assertEqual(result.exception.retry_after, 60)
