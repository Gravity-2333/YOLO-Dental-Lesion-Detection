from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from src.dental_detection.api.app import create_app
from src.dental_detection.api.dependencies import Principal, require_session
from src.dental_detection.api.case_backend import CaseBackend
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.case_publication import publish_review_case


class CaseApiTests(ReviewStoreTests):
    def setUp(self):
        super().setUp()
        migrate_case_workspace(self.root)
        draft = self.store.sync(self.owner, self.request())
        self.formal = self.store.commit(self.owner, self.raw.raw_version,
            expected_draft_revision=draft.draft_revision, epoch=1, publish=publish_review_case)
        self.box["category"] = "Impacted"
        self.store.sync(self.owner, self.request(draft.draft_revision))
        with self.store.connection() as connection:
            row = connection.execute("SELECT case_id,patient_id FROM saved_cases").fetchone()
            self.case_id, self.patient_id = row

    def client(self, owner):
        app = create_app(case_backend=CaseBackend(self.root))
        app.dependency_overrides[require_session] = lambda: Principal("session", owner)
        return TestClient(app, raise_server_exceptions=False)

    def test_bi42_list_detail_uses_published_revision(self):
        before = self.store.database.read_bytes()
        with self.client(self.owner) as client:
            response = client.get(f"/api/v1/cases?patient_id={self.patient_id}&page_size=1")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["total"], 1)
            self.assertEqual(response.json()["items"][0]["case_id"], self.case_id)
            response = client.get(f"/api/v1/cases/{self.case_id}")
            self.assertEqual(response.status_code, 200)
            detail = response.json()
            self.assertEqual(detail["original_asset_id"], self.raw.image_id)
            self.assertEqual(detail["models"][0]["revision_id"], self.formal.revision.revision_id)
            self.assertNotIn("storage_key", response.text)
            self.assertNotIn(str(self.root), response.text)
        self.assertEqual(self.store.database.read_bytes(), before)

    def test_bi43_foreign_case_not_found(self):
        before = self.store.database.read_bytes()
        with self.client("foreign") as client:
            response = client.get(f"/api/v1/cases/{self.case_id}")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "resource_not_found")
        self.assertNotIn(self.raw.raw_version, response.text)
        self.assertEqual(self.store.database.read_bytes(), before)
