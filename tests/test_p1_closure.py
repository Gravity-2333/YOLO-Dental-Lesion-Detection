from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from test_task_api import TaskApiTests, BASE, ORIGIN, PASSWORD, controlled_detection
from test_advice_api import AdviceApiTests
from test_task_schema import contents

from src.dental_detection import report_schema, advice_schema
from src.dental_detection.api.app import create_app
from src.dental_detection.api.dependencies import require_session, Principal
from src.dental_detection.api.model_backend import ModelBackend
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.services.model_catalog import ModelCatalogService


def schema(database):
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name").fetchall()


class LatestMigrationTests(TaskApiTests):
    def test_bi79_v7_failure_rolls_back_complete_schema_and_rows(self):
        before, definitions = contents(self.store.database), schema(self.store.database)
        with patch.object(report_schema, "now", side_effect=RuntimeError("injected v7 DDL failure")):
            with self.assertRaisesRegex(RuntimeError, "injected v7"):
                report_schema.migrate_report_workspace(self.root)
        self.assertEqual(contents(self.store.database), before)
        self.assertEqual(schema(self.store.database), definitions)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)

    def test_bi80_v8_failure_rolls_back_added_table_and_column(self):
        report_schema.migrate_report_workspace(self.root)
        before, definitions = contents(self.store.database), schema(self.store.database)
        with patch.object(advice_schema, "now", side_effect=RuntimeError("injected v8 DDL failure")):
            with self.assertRaisesRegex(RuntimeError, "injected v8"):
                advice_schema.migrate_advice_workspace(self.root)
        self.assertEqual(contents(self.store.database), before)
        self.assertEqual(schema(self.store.database), definitions)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertNotIn("advice_id", [row[1] for row in connection.execute("PRAGMA table_info(report_jobs)")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


class TaskClosureTests(AdviceApiTests):
    def blocker(self, started, release):
        def run(*args):
            started.set()
            if not release.wait(30):
                raise RuntimeError("Test release timed out")
            return controlled_detection(*args)
        return run

    def test_bi81_disconnected_client_keeps_task_busy_until_completion(self):
        started, release = Event(), Event()
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=self.blocker(started, release)) as inference:
            with api_runtime(self.root, passwords=self.passwords) as app:
                try:
                    first = TestClient(app, base_url=BASE)
                    try:
                        headers = self.login(first)
                        upload = self.upload(first, headers)
                        body = {**self.body([upload]), "model_ids": self.models[:1]}
                        accepted = self.submit(first, headers, body)
                        self.assertTrue(started.wait(10))
                    finally:
                        first.close()
                    with TestClient(app, base_url=BASE) as second:
                        csrf = second.get("/api/v1/session/bootstrap").json()["csrf_token"]
                        login = second.post("/api/v1/session/login", headers={**ORIGIN, "X-CSRF-Token": csrf}, json={"password": PASSWORD})
                        self.assertEqual(login.status_code, 200, login.text)
                        headers = {**ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
                        takeover = second.post("/api/v1/edit-lease/takeover", headers=headers, json={"tab_id": "second", "confirmed": True})
                        self.assertEqual(takeover.status_code, 200, takeover.text)
                        headers.update({"X-Tab-ID": "second", "X-Lease-Epoch": str(takeover.json()["epoch"])})
                        detail = second.get('/api/v1/tasks/' + accepted["task_id"])
                        self.assertEqual(detail.status_code, 200, detail.text)
                        self.assertEqual(detail.json()["status"], "running")
                        self.assertEqual(detail.json()["resolved_device"], "cpu")
                        self.assertEqual(detail.json()["model_ids"], self.models[:1])
                        busy = second.post("/api/v1/tasks", headers={**headers, "Idempotency-Key": "new-batch"}, json=body)
                        self.assertEqual(busy.status_code, 409, busy.text)
                        self.assertEqual(busy.json()["code"], "task_busy")
                        release.set()
                        result = self.wait(second, accepted["task_id"])
                        self.assertEqual(result["status"], "succeeded", result)
                        self.assertEqual(result["items"][0]["persistence_status"], "saved")
                finally:
                    release.set()
            self.assertEqual(inference.call_count, 1)

    def test_bi82_same_key_different_payload_never_changes_accepted_parameters(self):
        started, release = Event(), Event()
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=self.blocker(started, release)) as inference:
            with api_runtime(self.root, passwords=self.passwords) as app:
                try:
                    with TestClient(app, base_url=BASE) as client:
                        headers = self.login(client)
                        upload = self.upload(client, headers)
                        body = {**self.body([upload]), "model_ids": self.models[:1]}
                        accepted = self.submit(client, headers, body)
                        self.assertTrue(started.wait(10))
                        rejected = client.post("/api/v1/tasks", headers={**headers, "Idempotency-Key": "key"}, json={**body, "conf": 0.4})
                        self.assertEqual(rejected.status_code, 409, rejected.text)
                        self.assertEqual(rejected.json()["code"], "idempotency_conflict")
                        release.set()
                        self.assertEqual(self.wait(client, accepted["task_id"])["status"], "succeeded")
                        with self.store.connection() as connection:
                            self.assertEqual(connection.execute("SELECT COUNT(*) FROM task_controls").fetchone()[0], 1)
                finally:
                    release.set()
            self.assertEqual(inference.call_count, 1)
            self.assertEqual(inference.call_args.args[4], 0.25)


class ModelContractTests(unittest.TestCase):
    def test_ac21_catalog_serializes_registered_metadata_without_paths(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "private-weights-marker.pt"
            path.write_bytes(b"controlled catalog bytes")
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            registry = {
                "registered": dict(model_id="fixture-model", path=path, weights_sha256=checksum, architecture="fixture", role="primary"),
                "missing": dict(model_id="missing-model", path=path.parent / "missing.pt", weights_sha256=checksum),
            }
            app = create_app(model_backend=ModelBackend(ModelCatalogService(registry=registry, default_name="registered")))
            app.dependency_overrides[require_session] = lambda: Principal("fixture-session", "fixture-owner")
            with TestClient(app) as client:
                response = client.get("/api/v1/models")
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.assertEqual(value["default_model_id"], "fixture-model")
            self.assertEqual(value["device_options"], ["auto", "cpu", "cuda"])
            self.assertTrue(value["items"][0]["available"])
            self.assertFalse(value["items"][1]["available"])
            self.assertEqual(value["items"][1]["unavailable_code"], "model_missing")
            self.assertEqual(value["items"][0]["input_size"], 1280)
            self.assertEqual(value["items"][0]["class_map"]["1"], "Periapical_Lesion")
            self.assertNotIn("path", value["items"][0])
            self.assertNotIn("private-weights-marker", response.text)
