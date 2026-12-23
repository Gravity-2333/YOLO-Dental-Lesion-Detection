from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from src.dental_detection.api.app import create_app
from src.dental_detection.api.review_backend import LeasedReviewBackend
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.login_service import LoginService
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
from src.dental_detection.task_schema import migrate_task_workspace
from src.dental_detection.report_schema import migrate_report_workspace
from src.dental_detection.advice_schema import migrate_advice_workspace
from src.dental_detection.draft_trash_schema import migrate_draft_trash_workspace


class DraftLifecycleApiTests(ReviewStoreTests):
    def test_bi90_authenticated_discard_takeover_and_restore(self):
        for migrate in (migrate_case_workspace, migrate_legacy_source_workspace, migrate_task_workspace,
                        migrate_report_workspace, migrate_advice_workspace, migrate_draft_trash_workspace):
            migrate(self.root)
        password = PasswordStore(self.root / "security/password.json")
        password.initialize(self.owner, "synthetic-draft-lifecycle-password")
        login = LoginService(password)
        app = create_app(login_service=login, review_backend=LeasedReviewBackend(self.root, login.sessions.leases))
        base = "http://127.0.0.1:8001"
        route = f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}"

        def sign_in(client):
            pre = client.get("/api/v1/session/bootstrap").json()["csrf_token"]
            response = client.post("/api/v1/session/login", headers={"Origin": base, "X-CSRF-Token": pre},
                                   json={"password": "synthetic-draft-lifecycle-password"})
            self.assertEqual(response.status_code, 200)
            return {"Origin": base, "X-CSRF-Token": response.json()["csrf_token"]}

        def checked(response, status=200):
            self.assertEqual(response.status_code, status, response.text)
            return response.json()

        with TestClient(app, base_url=base, raise_server_exceptions=False) as a, \
                TestClient(app, base_url=base, raise_server_exceptions=False) as b:
            ha, hb = sign_in(a), sign_in(b)
            epoch = checked(a.post("/api/v1/edit-lease/acquire", headers=ha, json={"tab_id": "one"}))["epoch"]
            wa = {**ha, "X-Tab-ID": "one", "X-Lease-Epoch": str(epoch)}
            body = self.request().model_dump(mode="json")
            body["boxes"][0]["category"] = "Impacted"
            body["epoch"] = epoch
            draft = checked(a.put(route + "/draft", headers=wa, json=body))
            reset = checked(a.post(route + "/draft/discard", headers=wa,
                json=dict(epoch=epoch, expected_draft_revision=draft["draft_revision"])))
            trash = checked(b.get(route + "/draft/discarded"))
            self.assertEqual(trash["draft"]["boxes"][0]["category"], "Impacted")
            self.assertEqual(reset["boxes"][0]["category"], "Caries")
            # A new active draft must survive attempted recovery unchanged.
            body["expected_draft_revision"] = reset["draft_revision"]
            body["boxes"][0]["category"] = "Periapical_Lesion"
            draft = checked(a.put(route + "/draft", headers=wa, json=body))
            restore = dict(epoch=epoch, expected_draft_revision=draft["draft_revision"], snapshot_id=trash["snapshot_id"])
            denied = checked(a.post(route + "/draft/restore", headers=wa, json=restore), 409)
            self.assertEqual(denied["code"], "draft_restore_blocked")
            self.assertEqual(checked(a.get(route + "/draft")), draft)
            formal = checked(a.post(route + "/commit", headers=wa,
                json=dict(epoch=epoch, expected_draft_revision=draft["draft_revision"])))
            epoch_b = checked(b.post("/api/v1/edit-lease/takeover", headers=hb,
                                    json={"tab_id": "two", "confirmed": True}))["epoch"]
            self.assertGreater(epoch_b, epoch)
            rejected = checked(a.post(route + "/draft/restore", headers=wa, json=restore), 409)
            self.assertEqual(rejected["code"], "lease_conflict")
            wb = {**hb, "X-Tab-ID": "two", "X-Lease-Epoch": str(epoch_b)}
            restore["epoch"] = epoch_b
            result = checked(b.post(route + "/draft/restore", headers=wb, json=restore))
            self.assertEqual(result["draft"]["base_revision_id"], formal["revision"]["revision_id"])
            self.assertEqual(result["draft"]["boxes"][0]["category"], "Impacted")
            self.assertTrue(result["source"]["from_older_version"])
            self.assertEqual(result["source"]["raw_version"], self.raw.raw_version)
            self.assertEqual(checked(b.get(route + "/draft/recovery-source")), result["source"])
            checked(b.get(route + "/draft/discarded"), 404)
            self.assertEqual(checked(b.get(route + "/formal")), formal)
            checked(b.post(route + "/draft/restore", headers=wb, json=restore), 409)
            self.assertEqual(checked(b.get(route + "/draft")), result["draft"])
            self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
