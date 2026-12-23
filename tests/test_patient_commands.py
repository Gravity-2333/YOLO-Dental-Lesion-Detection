from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from test_task_api import TaskApiTests, BASE, controlled_detection
from src.dental_detection.api.runtime import api_runtime


class PatientCommandTests(TaskApiTests):
    def create(self, client, headers, key="create-patient"):
        body = {"display_name": "  API patient  ", "external_reference": " fixture-reference ", "notes": " fixture-notes "}
        response = client.post("/api/v1/patients", headers={**headers, "Idempotency-Key": key}, json=body)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["display_name"], "API patient")
        return response.json(), body

    def test_bi83_patient_lifecycle_idempotence_and_version_fence(self):
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                created, body = self.create(client, headers)
                repeated = client.post("/api/v1/patients", headers={**headers, "Idempotency-Key": "create-patient"}, json=body)
                self.assertEqual(repeated.json(), created)
                conflict = client.post("/api/v1/patients", headers={**headers, "Idempotency-Key": "create-patient"}, json={**body, "display_name": "different"})
                self.assertEqual(conflict.status_code, 409)
                self.assertEqual(conflict.json()["code"], "idempotency_conflict")
                path = "/api/v1/patients/" + created["patient_id"]
                update = dict(display_name="Updated", external_reference="updated-ref", notes="updated-notes", expected_updated_at=created["updated_at"])
                changed = client.put(path, headers={**headers, "Idempotency-Key": "patient-update"}, json=update)
                self.assertEqual(changed.status_code, 200, changed.text)
                changed = changed.json()
                self.assertNotEqual(changed["updated_at"], created["updated_at"])
                stale = client.put(path, headers={**headers, "Idempotency-Key": "stale-update"}, json=update)
                self.assertEqual(stale.status_code, 409)
                self.assertEqual(stale.json()["code"], "revision_conflict")
                archived = client.post(path + "/archive", headers={**headers, "Idempotency-Key": "patient-archive"}, json={"archived": True, "expected_updated_at": changed["updated_at"]})
                self.assertEqual(archived.status_code, 200, archived.text)
                self.assertTrue(archived.json()["archived"])
                self.assertNotIn(created["patient_id"], [row["patient_id"] for row in client.get("/api/v1/patients").json()["items"]])
                restored = client.post(path + "/archive", headers={**headers, "Idempotency-Key": "patient-restore"}, json={"archived": False, "expected_updated_at": archived.json()["updated_at"]})
                self.assertEqual(restored.status_code, 200, restored.text)
                self.assertFalse(restored.json()["archived"])
                self.assertEqual(client.get(path).json(), restored.json())
                with self.store.connection() as connection:
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM patients WHERE id=?", (created["patient_id"],)).fetchone()[0], 1)
                    self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_bi84_patient_archive_waits_for_accepted_task(self):
        started, release = Event(), Event()
        def detect(*args):
            started.set()
            if not release.wait(15):
                raise RuntimeError("Fixture release timed out")
            return controlled_detection(*args)
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=detect):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    created, _ = self.create(client, headers)
                    self.patient = created["patient_id"]
                    upload = self.upload(client, headers)
                    task = self.submit(client, headers, self.body([upload], auto_save=False))["task_id"]
                    try:
                        self.assertTrue(started.wait(10))
                        path = "/api/v1/patients/" + self.patient + "/archive"
                        body = {"archived": True, "expected_updated_at": created["updated_at"]}
                        blocked = client.post(path, headers={**headers, "Idempotency-Key": "archive-while-running"}, json=body)
                        self.assertEqual(blocked.status_code, 409, blocked.text)
                        self.assertEqual(blocked.json()["code"], "task_busy")
                        self.assertFalse(client.get("/api/v1/patients/" + self.patient).json()["archived"])
                    finally:
                        release.set()
                    self.assertEqual(self.wait(client, task)["status"], "succeeded")
                    archived = client.post(path, headers={**headers, "Idempotency-Key": "archive-while-running"}, json=body)
                    self.assertEqual(archived.status_code, 200, archived.text)
                    self.assertTrue(archived.json()["archived"])
