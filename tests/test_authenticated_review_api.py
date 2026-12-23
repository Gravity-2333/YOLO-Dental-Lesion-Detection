from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from src.dental_detection.api.app import create_app
from src.dental_detection.api.review_backend import LeasedReviewBackend
from src.dental_detection.api.case_backend import CaseBackend
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.login_service import LoginService


class AuthenticatedReviewApiTests(ReviewStoreTests):
    def test_bi52_password_login_takeover_and_real_review(self):
        migrate_case_workspace(self.root)
        password = PasswordStore(self.root / "security/password.json")
        password.initialize(self.owner, "synthetic-real-login-password")
        login = LoginService(password)
        app = create_app(login_service=login,
            review_backend=LeasedReviewBackend(self.root, login.sessions.leases), case_backend=CaseBackend(self.root))
        origin = {"Origin": "http://127.0.0.1:8001"}
        route = f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}"
        def sign_in(client):
            pre = client.get("/api/v1/session/bootstrap").json()["csrf_token"]
            response = client.post("/api/v1/session/login", headers={**origin, "X-CSRF-Token": pre},
                                   json={"password": "synthetic-real-login-password"})
            self.assertEqual(response.status_code, 200)
            return {**origin, "X-CSRF-Token": response.json()["csrf_token"]}
        with TestClient(app, base_url="http://127.0.0.1:8001", raise_server_exceptions=False) as a, \
                TestClient(app, base_url="http://127.0.0.1:8001", raise_server_exceptions=False) as b:
            headers_a, headers_b = sign_in(a), sign_in(b)
            response = a.post("/api/v1/edit-lease/acquire", headers=headers_a, json={"tab_id": "one"})
            self.assertEqual(response.status_code, 200)
            epoch = response.json()["epoch"]
            write_a = {**headers_a, "X-Tab-ID": "one", "X-Lease-Epoch": str(epoch)}
            body = self.request().model_dump(mode="json")
            body["epoch"] = epoch
            draft = a.put(route + "/draft", headers=write_a, json=body)
            self.assertEqual(draft.status_code, 200)
            commit = dict(epoch=epoch, expected_draft_revision=draft.json()["draft_revision"])
            result = a.post(route + "/commit", headers=write_a, json=commit)
            self.assertEqual(result.status_code, 200)
            takeover = b.post("/api/v1/edit-lease/takeover", headers=headers_b, json={"tab_id": "two", "confirmed": True})
            self.assertEqual(takeover.status_code, 200)
            self.assertGreater(takeover.json()["epoch"], epoch)
            rejected = a.post(route + "/commit", headers=write_a, json=commit)
            self.assertEqual(rejected.status_code, 409)
            self.assertEqual(rejected.json()["code"], "lease_conflict")
            write_b = {**headers_b, "X-Tab-ID": "two", "X-Lease-Epoch": str(takeover.json()["epoch"])}
            commit["epoch"] = takeover.json()["epoch"]
            repeated = b.post(route + "/commit", headers=write_b, json=commit)
            self.assertEqual(repeated.status_code, 200)
            self.assertEqual(repeated.json(), result.json())
            listing = b.get("/api/v1/cases")
            self.assertEqual(listing.status_code, 200)
            case_id = listing.json()["items"][0]["case_id"]
            detail = b.get(f"/api/v1/cases/{case_id}")
            self.assertEqual(detail.json()["models"][0]["revision_id"], result.json()["revision"]["revision_id"])
