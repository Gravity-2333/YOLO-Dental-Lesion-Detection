import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
from test_host_control import HostControlTests
from test_task_api import BASE, controlled_detection
from src.dental_detection.api.config import ApiConfig
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.host_control_client import submit
from src.dental_detection.host_control_files import MARKER, checksum, control_folder, publish, read_json
from src.dental_detection.host_models import HostModels, MODELS_FILE
from src.dental_detection.model_contract import file_sha256, CLASS_MAP
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup
from src.dental_detection.workspace_maintenance import public_status


class HostModelTests(HostControlTests):
    def setUp(self):
        super().setUp()
        self.candidate = self.root / "cases" / "model-artifacts" / "candidate-model.pt"
        self.candidate.parent.mkdir(parents=True)
        self.candidate.write_bytes(b"synthetic-checkpoint-for-registration-only")
        self.runtime = dict(commit="a" * 40, dirty=False, content_sha256="b" * 64,
            packages={"synthetic": "1"}, source="synthetic-runtime", python="synthetic", executable="synthetic")
        self.config = ApiConfig(host_control=True, launch_workspace=str(self.root))
        for target in ("src.dental_detection.api.runtime.runtime_identity", "src.dental_detection.model_runtime.runtime_identity"):
            controlled = patch(target, return_value=self.runtime)
            controlled.start()
            self.addCleanup(controlled.stop)

    def checked_fixture(self):
        # A controlled preflight receipt tests registration, not model loading.
        return dict(probe_version=2, weights_sha256=file_sha256(self.candidate), class_map=CLASS_MAP,
            input_size=1280, device="cpu", task="detect", runtime=self.runtime, runtime_sha256=checksum(self.runtime),
            module_types=["synthetic.Detector"], detection_count=0, synthetic_input=dict(width=64, height=64, rgb=128),
            source_path=str(self.candidate), owner_id=self.owner)

    def seed_checked_receipt(self):
        marker = read_json(self.root / MARKER)
        request_id = uuid4().hex
        operation = dict(action="model-check", path=str(self.candidate), expected_sha256=file_sha256(self.candidate))
        request = dict(format=1, run_id=marker["run_id"], request_id=request_id, command=operation)
        response = dict(format=1, run_id=marker["run_id"], request_id=request_id, request_sha256=checksum(request),
            status="succeeded", result=self.checked_fixture())
        folder = control_folder(self.root, marker["run_id"])
        # Receipt first: the real mailbox never attempts to load fake bytes.
        publish(folder / (request_id + ".response.json"), response)
        publish(folder / (request_id + ".request.json"), request)
        return marker["run_id"], request_id

    def registration(self, run_id, request_id, revision=0):
        return dict(action="model-register", check_run_id=run_id, check_request_id=request_id,
            expected_revision=revision, name="Synthetic compatible model", make_default=True)

    def test_bi109_register_restart_detect_missing_model_and_snapshot_restore(self):
        with api_runtime(self.root, self.config, passwords=self.passwords) as app:
            self.assertEqual(os.environ["YOLO_AUTOINSTALL"], "false")
            self.assertEqual(os.environ["YOLO_OFFLINE"], "true")
            run_id, request_id = self.seed_checked_receipt()
            arguments = ("model-register", "--check-run-id", run_id, "--check-request-id", request_id,
                "--expected-revision", "0", "--name", "Synthetic compatible model", "--make-default")
            accepted = self.cli(*arguments)
            identity = accepted["result"]["model_id"]
            self.assertEqual(identity, "sha256-" + file_sha256(self.candidate))
            self.assertTrue(accepted["result"]["restart_required"])
            repeated = self.cli("--request-id", accepted["request_id"], "--run-id", accepted["run_id"], *arguments)
            self.assertEqual(repeated, accepted)
            status = self.cli("model-status")
            self.assertEqual(status["revision"], 1)
            self.assertEqual(status["applied_request_id"], accepted["request_id"])
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                self.assertNotIn(identity, [value["model_id"] for value in client.get("/api/v1/models").json()["items"]])
                response = client.post("/api/v1/patients", headers={**headers, "Idempotency-Key": "blocked"}, json={"display_name": "blocked"})
                self.assertEqual(response.status_code, 409)
        with patch("src.dental_detection.workspace_maintenance._restart_target", ""):
            with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=controlled_detection) as detector:
                with api_runtime(self.root, self.config, passwords=self.passwords) as app:
                    with TestClient(app, base_url=BASE) as client:
                        headers = self.login(client)
                        catalog = client.get("/api/v1/models").json()
                        self.assertEqual(catalog["default_model_id"], identity)
                        self.assertTrue(next(value for value in catalog["items"] if value["model_id"] == identity)["available"])
                        self.assertEqual(client.get("/api/v1/settings").json()["detection"]["model_ids"], [identity])
                        upload = self.upload(client, headers)
                        body = dict(patient_id=self.patient, upload_ids=[upload], model_ids=[identity], device="cpu", auto_save=True)
                        task = self.submit(client, headers, body, "registered-detection")
                        final = self.wait(client, task["task_id"])
                        self.assertEqual(final["status"], "succeeded", final)
                        item = final["items"][0]
                        case_id = item["result_refs"]["case_id"]
                        route = f'/api/v1/reviews/{task["task_id"]}/{item["image_id"]}/{identity}/raw'
                        original = client.get(route).json()
                        self.assertNotIn(str(self.candidate), json.dumps(client.get("/api/v1/cases/" + case_id).json()))
                        self.candidate.write_bytes(b"changed-checkpoint")
                        current = next(value for value in client.get("/api/v1/models").json()["items"] if value["model_id"] == identity)
                        self.assertFalse(current["available"])
                        self.assertEqual(current["unavailable_code"], "model_digest_mismatch")
                        upload = self.upload(client, headers)
                        denied = client.post("/api/v1/tasks", headers={**headers, "Idempotency-Key": "changed-model"},
                            json={**body, "upload_ids": [upload]})
                        self.assertEqual(denied.status_code, 503, denied.text)
                        self.assertEqual(client.get(route).json(), original)
                        self.assertEqual(detector.call_count, 1)
            archive = create_workspace_backup(str(self.root))
            with ZipFile(archive) as saved:
                self.assertNotIn("data/cases/model-artifacts/candidate-model.pt", saved.namelist())
                self.assertFalse(any(name.endswith(MODELS_FILE) for name in saved.namelist()))
            with TemporaryDirectory() as temporary:
                restored = Path(temporary) / "restored"
                restore_workspace_backup(archive, restored, str(self.root))
                with api_runtime(restored, passwords=self.passwords) as app:
                    with TestClient(app, base_url=BASE) as client:
                        self.login(client)
                        self.assertEqual(client.get(route).json(), original)
                        response = client.get("/api/v1/cases/" + case_id)
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(response.json()["models"][0]["model_id"], identity)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)

    def test_bi110_model_publish_failure_preserves_config_and_source_writable(self):
        store = HostModels(self.root)
        initial = dict(check_run_id="1" * 32, check_request_id="2" * 32, expected_revision=0,
            name="Existing compatible model", make_default=False)
        store.register(self.owner, initial, self.checked_fixture(), runtime_provider=lambda: self.runtime,
            operation_id="3" * 32, run_id="4" * 32)
        from src.dental_detection.host_control_files import control_bucket
        path = control_bucket(self.root) / MODELS_FILE
        before = path.read_bytes()
        with api_runtime(self.root, self.config, passwords=self.passwords) as app:
            run_id, request_id = self.seed_checked_receipt()
            with patch("src.dental_detection.host_models.publish", side_effect=OSError("synthetic config publication failure")):
                failed = submit(self.root, self.registration(run_id, request_id, revision=1))
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(path.read_bytes(), before)
            self.assertFalse(public_status()["restart_required"])
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                response = client.post("/api/v1/patients", headers={**headers, "Idempotency-Key": "still-writable"}, json={"display_name": "still-writable"})
                self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
