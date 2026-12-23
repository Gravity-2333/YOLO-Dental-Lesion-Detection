import hashlib
from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from src.dental_detection.api.app import create_app
from src.dental_detection.api.dependencies import Principal, require_session
from src.dental_detection.api.review_backend import ReadOnlyReviewBackend


class ReviewApiTests(ReviewStoreTests):
    def client(self, owner):
        app = create_app(review_backend=ReadOnlyReviewBackend(self.root))
        app.dependency_overrides[require_session] = lambda: Principal("test-session", owner)
        return TestClient(app, raise_server_exceptions=False)

    @property
    def route(self):
        return f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}"

    def test_bi32_review_read_chain(self):
        draft = self.store.sync(self.owner, self.request())
        first = self.store.commit(self.owner, self.raw.raw_version,
                                  expected_draft_revision=draft.draft_revision, epoch=1,
                                  publish=lambda connection, result: True)
        self.box["category"] = "Impacted"
        draft = self.store.sync(self.owner, self.request(draft.draft_revision))
        latest = self.store.commit(self.owner, self.raw.raw_version,
                                   expected_draft_revision=draft.draft_revision, epoch=1,
                                   publish=lambda connection, result: True)
        self.box["category"] = "Periapical_Lesion"
        draft = self.store.sync(self.owner, self.request(draft.draft_revision))
        before = hashlib.sha256(self.store.database.read_bytes()).hexdigest()
        with self.client(self.owner) as client:
            raw = client.get(self.route + "/raw")
            self.assertEqual(raw.status_code, 200)
            self.assertEqual(raw.json(), self.raw.model_dump(mode="json"))
            formal = client.get(self.route + "/formal")
            self.assertEqual(formal.status_code, 200)
            self.assertEqual(formal.json(), latest.model_dump(mode="json"))
            response = client.get(self.route + "/draft")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), draft.model_dump(mode="json"))
            page1 = client.get(self.route + "/revisions?page_size=1").json()
            page2 = client.get(self.route + "/revisions?page_size=1&page=2").json()
            self.assertEqual(page1["total"], 2)
            self.assertEqual(page1["items"], [latest.revision.model_dump(mode="json")])
            self.assertEqual(page2["items"], [first.revision.model_dump(mode="json")])
        self.assertEqual(hashlib.sha256(self.store.database.read_bytes()).hexdigest(), before)

    def test_bi33_foreign_review_hidden(self):
        before = self.store.database.read_bytes()
        with self.client("other-owner") as client:
            response = client.get(self.route + "/raw")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "resource_not_found")
        self.assertNotIn(self.raw.raw_version, response.text)
        self.assertEqual(self.store.database.read_bytes(), before)
