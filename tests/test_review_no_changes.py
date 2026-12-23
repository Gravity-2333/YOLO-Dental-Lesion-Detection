from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from src.dental_detection.api.app import create_app
from src.dental_detection.api.review_backend import LeasedReviewBackend
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.login_service import LoginService


class ReviewNoChangesTests(ReviewStoreTests):
    def test_bi91_first_empty_commit_refused_then_explicit_confirmation_is_idempotent(self):
        migrate_case_workspace(self.root)
        passwords = PasswordStore(self.root / "security/password.json")
        passwords.initialize(self.owner, "synthetic-no-changes-password")
        login = LoginService(passwords)
        app = create_app(login_service=login, review_backend=LeasedReviewBackend(self.root, login.sessions.leases))
        base = "http://127.0.0.1:8001"
        route = f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}"
        with TestClient(app, base_url=base, raise_server_exceptions=False) as client:
            csrf = client.get("/api/v1/session/bootstrap").json()["csrf_token"]
            response = client.post("/api/v1/session/login", headers={"Origin": base, "X-CSRF-Token": csrf},
                                   json={"password": "synthetic-no-changes-password"})
            self.assertEqual(response.status_code, 200)
            headers = {"Origin": base, "X-CSRF-Token": response.json()["csrf_token"]}
            lease = client.post("/api/v1/edit-lease/acquire", headers=headers, json={"tab_id": "review"})
            self.assertEqual(lease.status_code, 200)
            epoch = lease.json()["epoch"]
            headers.update({"X-Tab-ID": "review", "X-Lease-Epoch": str(epoch)})
            body = self.request().model_dump(mode="json")
            body.update(epoch=epoch, all_confirmed=False)
            body["boxes"][0]["confirmed"] = False
            draft = client.put(route + "/draft", headers=headers, json=body)
            self.assertEqual(draft.status_code, 200)
            commit = dict(epoch=epoch, expected_draft_revision=draft.json()["draft_revision"])
            rejected = client.post(route + "/commit", headers=headers, json=commit)
            self.assertEqual(rejected.status_code, 409, rejected.text)
            self.assertEqual(rejected.json()["code"], "review_no_changes")
            self.assertEqual(client.get(route + "/draft").json(), draft.json())
            self.assertEqual(client.get(route + "/formal").status_code, 404)
            with self.store.connection() as connection:
                for table in ("review_revisions", "saved_cases", "case_results"):
                    self.assertEqual(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
            # Confirming one box is a real change; it does not imply confirm-all.
            body["expected_draft_revision"] = draft.json()["draft_revision"]
            body["boxes"][0]["confirmed"] = True
            updated = client.put(route + "/draft", headers=headers, json=body)
            self.assertEqual(updated.status_code, 200)
            commit["expected_draft_revision"] = updated.json()["draft_revision"]
            accepted = client.post(route + "/commit", headers=headers, json=commit)
            self.assertEqual(accepted.status_code, 200, accepted.text)
            self.assertEqual(accepted.json()["revision"]["review_status"], "unreviewed")
            self.assertFalse(accepted.json()["revision"]["all_confirmed"])
            self.assertTrue(accepted.json()["boxes"][0]["confirmed"])
            self.assertEqual(client.post(route + "/commit", headers=headers, json=commit).json(), accepted.json())
            # A later explicit confirm-all creates exactly one additional revision.
            body.update(expected_draft_revision=updated.json()["draft_revision"], all_confirmed=True)
            updated = client.put(route + "/draft", headers=headers, json=body)
            self.assertEqual(updated.status_code, 200)
            commit["expected_draft_revision"] = updated.json()["draft_revision"]
            confirmed = client.post(route + "/commit", headers=headers, json=commit)
            self.assertEqual(confirmed.status_code, 200, confirmed.text)
            self.assertEqual(confirmed.json()["revision"]["review_status"], "confirmed")
            self.assertTrue(confirmed.json()["revision"]["all_confirmed"])
            self.assertEqual(client.post(route + "/commit", headers=headers, json=commit).json(), confirmed.json())
            with self.store.connection() as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases").fetchone()[0], 1)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM case_results").fetchone()[0], 1)
            self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
