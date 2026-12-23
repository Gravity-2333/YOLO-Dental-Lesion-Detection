from contextlib import closing
import hashlib
import io
import json
from pathlib import Path
import sqlite3
from threading import Event
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from test_review_store import ReviewStoreTests
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
from src.dental_detection.task_schema import migrate_task_workspace
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.config import MODEL_REGISTRY
from src.dental_detection.task_store import TaskStore
from src.dental_detection.upload_store import UploadStore
from src.dental_detection.schemas.detection import DetectionRequest
from src.dental_detection.services.task_preparation import TaskPreparation
from src.dental_detection.services.task_pipeline import DetectionPipeline
from src.dental_detection.services.task_publication import publish_detection
from src.dental_detection.workspace_backup import create_workspace_backup
from src.dental_detection.workspace_maintenance import MaintenanceError

BASE = "http://127.0.0.1:8001"
ORIGIN = {"Origin": BASE}
PASSWORD = "synthetic-task-api-password"


def controlled_detection(name, path, source, *args):
    with Image.open(source) as image:
        original = image.copy()
    return dict(original=original, model_input=original.copy(), annotated=original.copy(),
                class_names={"0": "Caries", "1": "Periapical_Lesion", "2": "Impacted"},
                raw_detections=[dict(**{"class": "Caries"}, confidence=0.9, x1=1, y1=2, x2=20, y2=30)])


class TaskApiTests(ReviewStoreTests):
    def setUp(self):
        super().setUp()
        migrate_case_workspace(self.root)
        migrate_legacy_source_workspace(self.root)
        migrate_task_workspace(self.root)
        self.passwords = PasswordStore(self.root / "security/password.json")
        self.passwords.initialize(self.owner, PASSWORD)
        with self.store.connection() as connection:
            self.patient = connection.execute("SELECT patient_id FROM raw_results LIMIT 1").fetchone()[0]
        self.models = [model["model_id"] for model in MODEL_REGISTRY.values()]

    def login(self, client, tab="one"):
        csrf = client.get("/api/v1/session/bootstrap").json()["csrf_token"]
        response = client.post("/api/v1/session/login", headers={**ORIGIN, "X-CSRF-Token": csrf}, json={"password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        headers = {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}
        result = client.post("/api/v1/edit-lease/acquire", headers=headers, json={"tab_id": tab})
        self.assertEqual(result.status_code, 200, result.text)
        return {**headers, "X-Tab-ID": tab, "X-Lease-Epoch": str(result.json()["epoch"])}

    def upload(self, client, headers, data=None):
        data = data or (self.root / "cases/assets/fixture.png").read_bytes()
        response = client.post("/api/v1/uploads", headers=headers, files=[("files", ("image.png", data, "image/png"))])
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["items"][0]
        self.assertIsNone(result["error_code"], result)
        return result["upload"]["upload_id"]

    def body(self, uploads, *, auto_save=True):
        return dict(patient_id=self.patient, upload_ids=uploads, model_ids=self.models, device="cpu", auto_save=auto_save)

    def submit(self, client, headers, body, key="key"):
        response = client.post("/api/v1/tasks", headers={**headers, "Idempotency-Key": key}, json=body)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def wait(self, client, task):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/tasks/{task}")
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            if value["status"] not in {"queued", "running"}:
                return value
            time.sleep(0.05)
        self.fail("Task did not finish within 120 seconds")

    def full_flow(self, *, data=None):
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                upload = self.upload(client, headers, data)
                body = self.body([upload])
                accepted = self.submit(client, headers, body)
                self.assertEqual(self.submit(client, headers, body), accepted)
                final = self.wait(client, accepted["task_id"])
                self.assertEqual(final["status"], "succeeded", final)
                item = final["items"][0]
                self.assertEqual(item["persistence_status"], "saved")
                self.assertEqual(len(item["result_refs"]["models"]), 2)
                counts = []
                for model in item["result_refs"]["models"]:
                    route = f'/api/v1/reviews/{accepted["task_id"]}/{item["image_id"]}/{model["model_id"]}'
                    raw = client.get(route + "/raw")
                    self.assertEqual(raw.status_code, 200, raw.text)
                    counts.append(len(raw.json()["predictions"]))
                    formal = client.get(route + "/formal")
                    self.assertEqual(formal.json()["revision"]["review_status"], "unreviewed")
                    self.assertFalse(formal.json()["revision"]["all_confirmed"])
                case = client.get('/api/v1/cases/' + item["result_refs"]["case_id"])
                self.assertEqual(case.status_code, 200, case.text)
                self.assertEqual(len(case.json()["models"]), 2)
                public_assets = [case.json()["original_asset_id"]]
                by_model = {model["model_id"]: model for model in case.json()["models"]}
                for model in item["result_refs"]["models"]:
                    self.assertEqual(by_model[model["model_id"]]["model_input_asset_id"], model["model_input_asset_id"])
                    self.assertEqual(by_model[model["model_id"]]["annotated_asset_id"], model["annotated_asset_id"])
                    public_assets.extend([model["model_input_asset_id"], model["annotated_asset_id"]])
                for asset in public_assets:
                    response = client.get('/api/v1/assets/' + asset)
                    self.assertEqual(response.status_code, 200, response.text[:100])
                    self.assertEqual(response.headers["content-type"], "image/png")
                    self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                    with self.store.connection() as connection:
                        checksum = connection.execute("SELECT sha256 FROM image_assets WHERE id=?", (asset,)).fetchone()[0]
                    self.assertEqual(hashlib.sha256(response.content).hexdigest(), checksum)
                    with Image.open(io.BytesIO(response.content)) as image:
                        self.assertEqual(image.format, "PNG")
                self.assertEqual(self.submit(client, headers, body), accepted)
                self.assertNotIn(str(self.root), json.dumps(final))
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                response = client.get('/api/v1/tasks/' + accepted["task_id"])
                self.assertEqual(response.json(), final)
        return counts

    def test_bi58_authenticated_upload_detection_save_and_reopen(self):
        # The full 16-bit ramp also exercises rounding on both sides of every level.
        import numpy as np
        values = np.arange(65536, dtype=np.uint16).reshape(256, 256)
        expected = ((values.astype(np.uint32) + 128) // 257).astype(np.uint8)
        data = io.BytesIO()
        with Image.fromarray(values) as image:
            image.save(data, format="PNG")
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=controlled_detection) as inference:
            self.assertEqual(self.full_flow(data=data.getvalue()), [1, 1])
            self.assertEqual(inference.call_count, 2)
            for call in inference.call_args_list:
                with Image.open(call.args[2]) as stored:
                    self.assertEqual(stored.mode, "RGB")
                    np.testing.assert_array_equal(np.asarray(stored), np.repeat(expected[:, :, None], 3, axis=2))

    def test_bi59_takeover_cancels_later_item_and_keeps_current(self):
        started, release = Event(), Event()
        def blocking(*args):
            started.set()
            if not release.wait(30):
                raise RuntimeError("Test release timed out")
            return controlled_detection(*args)
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=blocking) as inference:
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    uploads = [self.upload(client, headers), self.upload(client, headers)]
                    body = self.body(uploads)
                    body["model_ids"] = self.models[:1]
                    first = UploadStore(self.root).get(self.owner, uploads[0])
                    with patch.object(UploadStore, "get", side_effect=[first, PermissionError("private location")]):
                        failed = client.post("/api/v1/tasks", headers={**headers, "Idempotency-Key": "key"}, json=body)
                    self.assertEqual(failed.status_code, 503, failed.text)
                    self.assertEqual(failed.json()["code"], "capability_unavailable")
                    self.assertEqual(failed.json()["details"], {"unavailable_ordinals": "1"})
                    self.assertNotIn("private location", failed.text)
                    with self.store.connection() as db:
                        self.assertIsNone(db.execute("SELECT 1 FROM task_controls").fetchone())
                        self.assertIsNone(db.execute("SELECT 1 FROM idempotency_records WHERE action='detect'").fetchone())
                    accepted = self.submit(client, headers, body)
                    try:
                        self.assertTrue(started.wait(20))
                        with patch.object(UploadStore, "get", side_effect=AssertionError("Unexpected input reread")):
                            self.assertEqual(self.submit(client, headers, body), accepted)
                        with self.assertRaises(MaintenanceError):
                            create_workspace_backup(str(self.root))
                        takeover = client.post("/api/v1/edit-lease/takeover", headers=headers, json={"tab_id": "two", "confirmed": True})
                        new_headers = {**headers, "X-Tab-ID": "two", "X-Lease-Epoch": str(takeover.json()["epoch"])}
                        route = f'/api/v1/tasks/{accepted["task_id"]}/cancel'
                        self.assertEqual(client.post(route, headers=headers).json()["code"], "lease_conflict")
                        self.assertTrue(client.post(route, headers=new_headers).json()["cancel_requested"])
                    finally:
                        release.set()
                    result = self.wait(client, accepted["task_id"])
                    self.assertEqual(result["status"], "cancelled", result)
                    self.assertEqual([item["status"] for item in result["items"]], ["succeeded", "cancelled"])
                    self.assertEqual(result["items"][0]["persistence_status"], "saved")
                    self.assertEqual(client.post(route, headers=new_headers).json(), result)
                self.assertEqual(inference.call_count, 1)

    def test_bi60_restart_interrupts_only_unfinished_items(self):
        uploads = UploadStore(self.root)
        data = (self.root / "cases/assets/fixture.png").read_bytes()
        ids = [uploads.create(self.owner, io.BytesIO(data), "fixture.png")[0]["upload_id"] for _ in range(2)]
        tasks = TaskStore(self.root)
        body = DetectionRequest(**self.body(ids, auto_save=False))
        accepted = tasks.submit(self.owner, "lost-session", body, "key", prepare=TaskPreparation(uploads))
        execution = tasks.claim()
        item = tasks.next_item(execution)
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=controlled_detection) as inference:
            output = DetectionPipeline(self.root, uploads)(execution, item)
            tasks.finish_item(execution, item["ordinal"], publish=lambda connection, authority, row: publish_detection(connection, authority, row, output))
            tasks.next_item(execution)
            completed = tasks.detail(self.owner, accepted.task_id).items[0].model_dump()
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    result = client.get(f"/api/v1/tasks/{accepted.task_id}").json()
                    self.assertEqual(result["status"], "interrupted")
                    self.assertEqual([item["status"] for item in result["items"]], ["succeeded", "interrupted"])
                    self.assertEqual(tasks.detail(self.owner, accepted.task_id).items[0].model_dump(), completed)
            self.assertEqual(inference.call_count, 2)

    def test_bi61_real_dual_cpu_http_flow(self):
        project = Path(__file__).resolve().parents[1]
        manifest = json.loads((project / "artifacts/P0-05/samples-and-scenarios.json").read_text(encoding="utf-8"))
        sample = manifest["samples"][0]
        data = (project / sample["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), sample["sha256"])
        counts = self.full_flow(data=data)
        self.assertTrue(all(count > 0 for count in counts), counts)

    def test_bi62_case_save_failure_preserves_original_results(self):
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=controlled_detection), \
                patch("src.dental_detection.services.task_publication.publish_review_case", side_effect=RuntimeError("injected save failure")):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    upload = self.upload(client, headers)
                    task = self.submit(client, headers, self.body([upload]))["task_id"]
                    result = self.wait(client, task)
                    self.assertEqual(result["status"], "partial", result)
                    item = result["items"][0]
                    self.assertEqual(item["persistence_status"], "failed")
                    self.assertIsNone(item["result_refs"]["case_id"])
                    self.assertEqual(len(item["result_refs"]["models"]), 2)
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute("SELECT COUNT(*) FROM raw_results WHERE task_id=?", (task,)).fetchone()[0], 2)
                        self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases WHERE task_id=?", (task,)).fetchone()[0], 0)
                        self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions WHERE raw_version IN (SELECT raw_version FROM raw_results WHERE task_id=?)", (task,)).fetchone()[0], 0)
                    retry_body = dict(task_id=task, image_id=item["image_id"], model_id=self.models[0])
                    retry_headers = {**headers, "Idempotency-Key": "manual-retry"}
                    saved = client.post("/api/v1/cases", headers=retry_headers, json=retry_body)
                    self.assertEqual(saved.status_code, 200, saved.text)
                    self.assertEqual(client.post("/api/v1/cases", headers=retry_headers, json=retry_body).json(), saved.json())
                    restored = client.get(f"/api/v1/tasks/{task}").json()
                    self.assertEqual(restored["status"], "succeeded", restored)
                    self.assertEqual(restored["items"][0]["persistence_status"], "saved")
                    detail = client.get("/api/v1/cases/" + saved.json()["case_id"]).json()
                    self.assertEqual(len(detail["models"]), 2)
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases WHERE task_id=?", (task,)).fetchone()[0], 1)
                        self.assertEqual(connection.execute("SELECT COUNT(*) FROM raw_results WHERE task_id=?", (task,)).fetchone()[0], 2)
                        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
