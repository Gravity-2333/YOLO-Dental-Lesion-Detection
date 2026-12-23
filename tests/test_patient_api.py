import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from src.dental_detection.api.app import create_app
from src.dental_detection.api.dependencies import Principal, require_session
from src.dental_detection.api.patient_backend import PatientBackend
from src.dental_detection.workspace_store import WorkspaceStore


class PatientApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = WorkspaceStore(self.temp.name)
        self.owner = self.store.create_user("owner", "owner", user_id="owner")
        self.other = self.store.create_user("other", "other", user_id="other")
        self.store.create_patient(self.owner.id, "Straße 同名", patient_id="patient.a", notes="仅备注匹配")
        self.store.create_patient(self.owner.id, "Straße 同名", patient_id="patient.b", external_reference="编号%_2")
        self.store.create_patient(self.owner.id, "Straße 归档", patient_id="patient.c")
        self.foreign = self.store.create_patient(self.other.id, "foreign", patient_id="foreign")
        with self.store._connection() as connection:
            connection.execute("UPDATE patients SET is_archived=1 WHERE id='patient.c'")
            connection.execute("UPDATE patients SET updated_at='2026-10-16T00:00:00+00:00'")
        app = create_app(patient_backend=PatientBackend(self.temp.name))
        app.dependency_overrides[require_session] = lambda: Principal("session", self.owner.id)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)

    def digest(self):
        return hashlib.sha256(self.store.database_path.read_bytes()).hexdigest()

    def test_bi23_readonly_patient_query(self):
        before = self.digest()
        with patch("src.dental_detection.workspace_store.ensure_app_dirs", side_effect=AssertionError("GET must not initialize")):
            response = self.client.get("/api/v1/patients?page=2&page_size=1")
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual((data["total"], data["page"], data["page_size"]), (2, 2, 1))
            self.assertEqual(data["items"][0]["patient_id"], "patient.b")
            detail = self.client.get("/api/v1/patients/patient.b")
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.json(), data["items"][0])
            self.assertNotIn("owner_user_id", detail.json())
            self.assertNotIn(self.temp.name, detail.text)
            for params, total, ids in [
                ({"keyword": " STRASSE ", "page_size": 1, "page": 2}, 2, ["patient.b"]),
                ({"keyword": "%_"}, 1, ["patient.b"]),
                ({"keyword": "PATIENT.C"}, 0, []),
                ({"keyword": "PATIENT.C", "include_archived": True}, 1, ["patient.c"]),
                ({"keyword": "仅备注匹配"}, 0, []),
                ({"keyword": "foreign", "include_archived": True}, 0, []),
                ({"keyword": "同名", "page": 10**20}, 2, []),
            ]:
                with self.subTest(params=params):
                    response = self.client.get("/api/v1/patients", params=params)
                    self.assertEqual(response.status_code, 200, response.text)
                    data = response.json()
                    self.assertEqual((data["total"], [item["patient_id"] for item in data["items"]]), (total, ids))
            self.assertEqual(self.client.get("/api/v1/patients", params={"keyword": "文" * 201}).status_code, 422)
        self.assertEqual(self.digest(), before)

    def test_bi24_foreign_patient_rejected(self):
        before = self.digest()
        response = self.client.get("/api/v1/patients/foreign")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "resource_not_found")
        self.assertNotIn("foreign", response.text)
        self.assertEqual(self.digest(), before)
