import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from test_task_api import TaskApiTests, BASE
from src.dental_detection.api.config import ApiConfig
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.host_control_client import submit
from src.dental_detection.host_control_files import HostControlError, MARKER, read_json, control_folder
from src.dental_detection.launch_workspace import LaunchWorkspace
from src.dental_detection.settings_store import AiSettings
from src.dental_detection.workspace_backup import inspect_workspace_backup
from src.dental_detection.workspace_maintenance import public_status


class HostControlTests(TaskApiTests):
    def setUp(self):
        super().setUp()
        profile = patch.dict(os.environ, LOCALAPPDATA=str(self.root / "synthetic-local-profile"))
        profile.start()
        self.addCleanup(profile.stop)
        restart = patch("src.dental_detection.workspace_maintenance._restart_target", "")
        restart.start()
        self.addCleanup(restart.stop)

    def cli(self, *args, workspace=None):
        script = Path(__file__).resolve().parents[1] / "scripts/host_maintenance.py"
        environment = dict(os.environ, PYTHONIOENCODING="utf-8", USERPROFILE=str(self.root / "synthetic-host-home"),
            HOME=str(self.root / "synthetic-host-home"))
        result = subprocess.run([sys.executable, str(script), "--workspace", str(workspace or self.root), *args],
            capture_output=True, text=True, encoding="utf-8", env=environment, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[:1200])
        return json.loads(result.stdout)

    def test_bi107_private_cli_backup_replay_inspect_and_restart_boundary(self):
        with TemporaryDirectory() as temporary:
            self._backup_restore_restart(Path(temporary) / "restored")

    def _backup_restore_restart(self, target):
        config = ApiConfig(host_control=True, launch_workspace=str(self.root))
        local = AiSettings(storage_dir=str(self.root), api_key="synthetic-local-key-not-in-backup", advice_style="医生版",
            auto_save=True, save_history=False, history_limit=1)
        password_before = self.passwords.path.read_bytes()
        with api_runtime(self.root, config, passwords=self.passwords, settings_provider=lambda: local) as app:
            marker = read_json(self.root / MARKER)
            private = control_folder(self.root, marker["run_id"])
            self.assertTrue(private.is_dir())
            first = self.cli("backup")
            self.assertEqual(first["status"], "succeeded")
            archive = Path(first["result"]["archive"])
            files = list((self.root / "backups").glob("*.zip"))
            retry = self.cli("--request-id", first["request_id"], "--run-id", first["run_id"], "backup")
            self.assertEqual(first, retry)
            self.assertEqual(list((self.root / "backups").glob("*.zip")), files)
            inspected = self.cli("inspect", "--archive", str(archive))
            self.assertEqual(inspected["result"]["sha256"], first["result"]["sha256"])
            self.assertFalse(inspected["result"]["contains_api_key"])
            self.assertEqual(inspected["result"]["database_version"], 6)
            with ZipFile(archive) as package:
                self.assertFalse(any("host-control" in name or "security/" in name for name in package.namelist()))
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                self.assertEqual(client.post("/api/v1/maintenance/backup", headers={"Origin": BASE}).status_code, 404)
                route = "/api/v1/patients/" + self.patient
                original = client.get(route).json()
                changed = dict(display_name="after-backup", expected_updated_at=original["updated_at"])
                response = client.put(route, json=changed, headers={**headers, "Idempotency-Key": "after-backup"})
                self.assertEqual(response.status_code, 200, response.text)
                restore_args = ("restore", "--archive", str(archive), "--target", str(target),
                    "--expected-sha256", inspected["result"]["sha256"])
                with patch("src.dental_detection.settings_store.save_settings") as save:
                    restored = self.cli(*restore_args)
                    save.assert_not_called()
                self.assertTrue(restored["result"]["restart_required"])
                self.assertTrue(Path(restored["result"]["safety_backup"]).is_file())
                files = list((self.root / "backups").glob("*.zip"))
                retried = self.cli("--request-id", restored["request_id"], "--run-id", restored["run_id"], *restore_args)
                self.assertEqual(restored, retried)
                self.assertEqual(files, list((self.root / "backups").glob("*.zip")))
                selection = self.cli("selection")
                # Windows PowerShell may create HOME/AppData/Roaming while
                # checking ACLs; the forbidden side effect is our app settings.
                self.assertFalse((self.root / "synthetic-host-home/YOLO-Dental-Lesion-Detection").exists(),
                    "Read-only CLI initialized legacy host settings")
                self.assertEqual(Path(selection["active"]), target)
                self.assertEqual(selection["restore_id"], restored["request_id"])
                self.assertEqual(client.get(route).json()["display_name"], "after-backup")
                self.assertTrue(client.get("/api/v1/maintenance/status").json()["restart_required"])
                self.assertEqual(client.post("/api/v1/patients", json={"display_name": "blocked"},
                    headers={**headers, "Idempotency-Key": "blocked"}).status_code, 409)
                record = LaunchWorkspace(self.root).read()
                self.assertNotIn(local.api_key, json.dumps(record))
                self.assertEqual(record["preferences"]["advice_style"], "医生版")
        self.assertFalse((self.root / MARKER).exists())
        # Private receipts survive shutdown for an uncertain CLI result.
        self.assertTrue((private / (first["request_id"] + ".response.json")).is_file())
        retained = self.cli("--request-id", first["request_id"], "--run-id", first["run_id"], "result")
        self.assertEqual(retained, first)
        self.assertEqual(list((self.root / "backups").glob("*.zip")), files)
        retained_restore = self.cli("--request-id", restored["request_id"], "--run-id", restored["run_id"], "result")
        self.assertEqual(retained_restore, restored)
        self.assertEqual(self.passwords.path.read_bytes(), password_before)
        self.assertEqual(LaunchWorkspace(self.root).selected(), target)
        # A new process starts with an empty in-memory restart barrier. Reopen
        # the selected target with the original anchor and original host secrets.
        with patch("src.dental_detection.workspace_maintenance._restart_target", ""):
            with api_runtime(target, config, passwords=self.passwords,
                    settings_provider=lambda: AiSettings(api_key=local.api_key, advice_style="患者版")) as app:
                new_marker = read_json(target / MARKER)
                self.assertNotEqual(new_marker["run_id"], first["run_id"])
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(client.get(route).json()["display_name"], original["display_name"])
                    self.assertFalse(client.get("/api/v1/settings").json()["detection"]["auto_save"],
                        "Legacy chat autosave must never enable case autosave")
                    self.assertFalse(client.get("/api/v1/maintenance/status").json()["restart_required"])
                with self.assertRaises(HostControlError):
                    submit(target, dict(action="backup"), request_id=first["request_id"], expected_run_id=first["run_id"])
                next_backup = self.cli("backup", workspace=target)
                next_details = inspect_workspace_backup(next_backup["result"]["archive"])
                self.assertEqual(next_details["preferences"]["advice_style"], "医生版")
                self.assertTrue(next_details["preferences"]["auto_save"], "Legacy chat preference must remain intact")
                with ZipFile(next_backup["result"]["archive"]) as package:
                    self.assertNotIn(local.api_key, package.read("preferences.json").decode("utf-8"))
                relocated_target = target.parent / "relocated"
                relocated = self.cli("relocate", "--target", str(relocated_target), workspace=target)
                self.assertTrue(relocated["result"]["source_retained"])
                self.assertEqual(Path(relocated["result"]["source_dir"]), target)
                self.assertTrue((target / "workspace/workspace.sqlite3").is_file())
                repeated = self.cli("--request-id", relocated["request_id"], "--run-id", relocated["run_id"],
                    "relocate", "--target", str(relocated_target), workspace=target)
                self.assertEqual(repeated, relocated)
                self.assertEqual(LaunchWorkspace(self.root).selected(), relocated_target)
                self.assertTrue(public_status()["restart_required"])
                preserved = LaunchWorkspace(self.root).read()["preferences"]
                self.assertFalse(preserved["save_history"])
                self.assertEqual(preserved["history_limit"], 1)
        with patch("src.dental_detection.workspace_maintenance._restart_target", ""):
            with api_runtime(relocated_target, config, passwords=self.passwords, settings_provider=lambda: local) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(client.get(route).json()["display_name"], original["display_name"])
                    self.assertFalse(client.get("/api/v1/maintenance/status").json()["restart_required"])
                from src.dental_detection.review_store import ReviewStore
                self.assertEqual(ReviewStore(relocated_target).raw(self.owner, self.raw.raw_version), self.raw)
        with self.store.connection() as connection:
            self.assertEqual(connection.execute("SELECT display_name FROM patients WHERE id=?", (self.patient,)).fetchone()[0], "after-backup")
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)

    def test_bi108_failed_activation_keeps_previous_selection_and_source_writable(self):
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / "inactive-copy"
            config = ApiConfig(host_control=True, launch_workspace=str(self.root))
            with api_runtime(self.root, config, passwords=self.passwords,
                    settings_provider=lambda: AiSettings(storage_dir=str(self.root))) as app:
                backup = self.cli("backup")
                selection = LaunchWorkspace(self.root)
                # Seed an existing valid selection; a failed later replacement
                # must leave its exact bytes and revision intact.
                selection.activate(self.root, self.root, self.owner, {}, "a" * 32, backup["result"]["sha256"])
                from src.dental_detection.host_control_files import control_bucket
                from src.dental_detection.launch_workspace import SELECTION
                state_path = control_bucket(self.root) / SELECTION
                before = state_path.read_bytes()
                with patch("src.dental_detection.launch_workspace.publish", side_effect=OSError("synthetic publication failure")):
                    failed = submit(self.root, dict(action="relocate", target=str(target)))
                self.assertEqual(failed["status"], "failed")
                self.assertEqual(failed["code"], "host_operation_failed")
                self.assertEqual(state_path.read_bytes(), before)
                self.assertEqual(selection.selected(), self.root)
                self.assertFalse(public_status()["restart_required"])
                self.assertTrue((target / "workspace/workspace.sqlite3").is_file())
                self.assertEqual(inspect_workspace_backup(backup["result"]["archive"])["manifest"]["database_version"], 6)
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    response = client.post("/api/v1/patients", json={"display_name": "still-writable"},
                        headers={**headers, "Idempotency-Key": "after-failed-restore"})
                    self.assertEqual(response.status_code, 201, response.text)
                self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
