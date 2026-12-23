import unittest
from unittest.mock import Mock
from fastapi.testclient import TestClient
from src.dental_detection.api.app import create_app
from src.dental_detection.api.dependencies import require_session, require_write, get_backend, get_review_backend, Principal
from src.dental_detection.api.errors import ApiError


class ApiContractTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.backend = Mock()
        self.app.dependency_overrides[get_backend] = lambda: self.backend

    def authorize(self, write=False):
        self.app.dependency_overrides[require_write if write else require_session] = (
            lambda: Principal("test-session", "test-owner"))

    def error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        body = response.json()
        self.assertEqual(set(body), {"code", "message", "request_id", "details"})
        self.assertEqual(body["code"], code)
        self.assertEqual(body["request_id"], response.headers["x-request-id"])
        self.assertEqual(len(body["request_id"]), 32)

    def test_ac01_unauthenticated_case(self):
        self.error(self.client.get("/api/v1/cases/case-one"), 401, "authentication_required")
        self.backend.case_detail.assert_not_called()

    def test_ac02_reject_path_input(self):
        self.authorize(write=True)
        response = self.client.post("/api/v1/tasks", headers={"Idempotency-Key": "key"}, json={
            "patient_id": "patient", "upload_ids": ["upload"], "model_ids": ["model"],
            "storage_dir": "C:/secret-patient-data"})
        self.error(response, 422, "validation_error")
        self.assertNotIn("secret-patient-data", response.text)
        self.backend.submit_detection.assert_not_called()

    def test_ac03_revision_conflict(self):
        self.authorize(write=True)
        self.backend.submit_report.side_effect = ApiError("revision_conflict")
        response = self.client.post("/api/v1/reports", headers={"Idempotency-Key": "key"}, json={
            "task_id": "task", "image_id": "image", "model_id": "model", "format": "docx",
            "target": {"source": "reviewed", "revision_id": "revision"}})
        self.error(response, 409, "revision_conflict")

    def test_ac04_foreign_asset(self):
        self.authorize()
        self.backend.asset.side_effect = ApiError("resource_not_found")
        self.error(self.client.get("/api/v1/assets/foreign"), 404, "resource_not_found")

    def test_ac05_unavailable_backend(self):
        self.authorize()
        del self.app.dependency_overrides[get_backend]
        self.error(self.client.get("/api/v1/cases/case-one"), 503, "capability_unavailable")

    def test_ac06_health(self):
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "business_ready": False})
        self.assertEqual(self.backend.mock_calls, [])

    def test_ac33_maintenance_status_requires_auth_and_redacts_restart_target(self):
        from unittest.mock import patch
        from src.dental_detection import workspace_maintenance as maintenance
        route = "/api/v1/maintenance/status"
        self.error(self.client.get(route), 401, "authentication_required")
        self.authorize()
        with patch.object(maintenance, "_restart_target", ""), patch.object(maintenance, "_active_operations", 0):
            with maintenance.background_operation():
                response = self.client.get(route)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), dict(active_operations=1, restart_required=False, host_controls_only=True, maintenance_active=False))
            maintenance.mark_restart_required("C:/synthetic-private/restore-target")
            response = self.client.get(route)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), dict(active_operations=0, restart_required=True, host_controls_only=True, maintenance_active=False))
            self.assertNotIn("synthetic-private", response.text)
            self.assertNotIn("restart_target", response.text)
            self.assertEqual(self.backend.mock_calls, [])

    def test_ac07_missing_revision(self):
        self.authorize(write=True)
        response = self.client.post("/api/v1/reports", headers={"Idempotency-Key": "key"}, json={
            "task_id": "task", "image_id": "image", "model_id": "model", "format": "docx",
            "target": {"source": "reviewed"}})
        self.error(response, 422, "validation_error")
        self.backend.submit_report.assert_not_called()

    def test_ac08_internal_error_redaction(self):
        self.authorize()
        self.backend.case_detail.side_effect = RuntimeError("SECRET_MARKER C:/private traceback")
        response = self.client.get("/api/v1/cases/case-one")
        self.error(response, 500, "internal_error")
        self.assertNotIn("SECRET_MARKER", response.text)
        self.assertNotIn("traceback", response.text)

    def test_ac09_case_response(self):
        self.authorize()
        self.backend.case_detail.return_value = {
            "case_id": "case-one", "patient_id": "patient", "title": "旧病例",
            "note": "", "created_at": "2026-10-16T08:00:00+08:00", "capability": "summary_only"}
        response = self.client.get("/api/v1/cases/case-one")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["created_at"], "2026-10-16T00:00:00Z")
        self.assertEqual(body["models"], [])
        self.assertIsNone(body["original_asset_id"])

    def test_ac10_case_rejects_internal_fields(self):
        self.authorize()
        self.backend.case_detail.return_value = {
            "case_id": "case-one", "patient_id": "patient", "title": "旧病例", "note": "",
            "created_at": "2026-10-16T00:00:00Z", "capability": "summary_only",
            "storage_key": "C:/SECRET_MARKER/case.json"}
        response = self.client.get("/api/v1/cases/case-one")
        self.error(response, 500, "internal_error")
        self.assertNotIn("SECRET_MARKER", response.text)

    def test_ul09_rejects_nonlocal_configuration(self):
        from src.dental_detection.api.config import ApiConfig
        with self.assertRaisesRegex(ValueError, "loopback"):
            ApiConfig(host="0.0.0.0")

    def review_setup(self):
        self.authorize(write=True)
        backend = Mock()
        self.app.dependency_overrides[get_review_backend] = lambda: backend
        box = {"box_id": "manual-one", "source": "manual", "category": "Caries",
               "rectangle": {"x1": 1, "y1": 2, "x2": 20, "y2": 30},
               "included": True, "confirmed": False}
        return backend, box

    def test_ac11_duplicate_review_boxes(self):
        backend, box = self.review_setup()
        response = self.client.put("/api/v1/reviews/task/image/model/draft", json={
            "expected_draft_revision": 0, "epoch": 1, "raw_version": "raw-one", "boxes": [box, box]})
        self.error(response, 422, "validation_error")
        backend.sync.assert_not_called()

    def test_ac12_manual_confidence_rejected(self):
        backend, box = self.review_setup()
        box["confidence"] = 0.9
        response = self.client.put("/api/v1/reviews/task/image/model/draft", json={
            "expected_draft_revision": 0, "epoch": 1, "raw_version": "raw-one", "boxes": [box]})
        self.error(response, 422, "validation_error")
        backend.sync.assert_not_called()

    def test_ac13_draft_then_explicit_commit(self):
        backend, box = self.review_setup()
        backend.sync.return_value = {"raw_version": "raw-one", "base_revision_id": None,
                                     "draft_revision": 1, "boxes": [box], "updated_at": "2026-10-16T00:00:00Z"}
        response = self.client.put("/api/v1/reviews/task/image/model/draft", json={
            "expected_draft_revision": 0, "epoch": 2, "raw_version": "raw-one", "boxes": [box]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["draft_revision"], 1)
        backend.commit.assert_not_called()
        args = backend.sync.call_args.args
        self.assertEqual(args[1:4], ("task", "image", "model"))
        self.assertEqual(args[4].epoch, 2)
        backend.commit.return_value = {
            "revision": {"revision_id": "revision-one", "parent_revision_id": None,
                         "raw_version": "raw-one", "review_status": "modified", "all_confirmed": False,
                         "created_at": "2026-10-16T00:00:01Z"}, "boxes": [box]}
        response = self.client.post("/api/v1/reviews/task/image/model/commit",
                                    json={"expected_draft_revision": 1, "epoch": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["revision"]["revision_id"], "revision-one")
        backend.commit.assert_called_once()
        self.assertEqual(backend.commit.call_args.args[4].expected_draft_revision, 1)
