from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from PIL import Image
import app
from src.dental_detection import assistant, gradio_files, settings_store, workspace_maintenance as maintenance
from src.dental_detection import workspace_backup as backup
from src.dental_detection.case_snapshot import load_case_snapshot
from src.dental_detection.conversation_store import save_conversation
from src.dental_detection.detection_review import apply_review, prepare_review
from src.dental_detection.history_store import append_history_records, list_history_records
from src.dental_detection.personal_workspace import create_personal_patient, record_completed_detection
from src.dental_detection.ui_backup import (
    build_backup_controls, create_workspace_backup_ui, validate_workspace_backup_ui, restore_workspace_backup_ui,
)
from src.dental_detection.workspace_store import WorkspaceStore


class WorkspaceBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.temp.name)
        self.root = self.base / "source"
        self.config = self.base / "configuration" / "settings.json"
        self.config.parent.mkdir()
        for module in (settings_store, assistant, app):
            for key, value in (("APP_HOME", self.config.parent), ("CONFIG_PATH", self.config)):
                self.stack.enter_context(patch.object(module, key, value))
        self.stack.enter_context(patch.object(maintenance, "_restart_target", ""))
        self.stack.enter_context(patch.object(gradio_files, "DOWNLOAD_CACHE_ROOT", self.base / "cache"))
        self.settings = settings_store.AiSettings(storage_dir=str(self.root), key_mode="直接 Key 值",
                    api_key="secret-that-must-never-enter-backups", save_api_key=True,
                    custom_prompt="备份里的影像复核提示词", base_url="https://original.example/v1")
        settings_store.save_settings(self.settings, migrate_data=False)
        task = record_completed_detection(str(self.root), "personal-self", "model-a", parameters={}, result_summary={})
        create_personal_patient(str(self.root), "隔离患者")
        image = Image.new("RGB", (128, 64), "#777777")
        result = prepare_review({"model": "model-a", "model_path": "C:/models/evidence.pt", "original": image,
            "model_input": image, "annotated": image,
            "detections": [{"class": "Caries", "confidence": 0.8, "x1": 10, "y1": 10, "x2": 30, "y2": 25},
                           {"class": "Impacted", "confidence": 0.6, "x1": 60, "y1": 20, "x2": 80, "y2": 35}]})
        result = apply_review(result, "edit", "box-1", "Periapical Lesion", True)
        result = apply_review(result, "edit", "box-2", "Impacted", False)
        self.state = [{"name": "fixture.png", "patient_id": "personal-self", "task_id": task.id,
                       "result": result, "all_results": [result], "advice": "隔离复核意见", "summary": {}, "quality_text": "正常"}]
        append_history_records(self.state, str(self.root))
        app.export_word_report(self.state, "fixture.png", str(self.root))
        saved = app.save_case_record(self.state, "fixture.png", "BK-001", "病例备注", str(self.root), "personal-self")
        self.case_name = saved[1]["value"]
        save_conversation([{"role": "assistant", "content": "复核意见"}], str(self.root), patient_id="personal-self")
        for folder, name, text in (("cases_trash", "case_trash.json", '{"case_id":"trash"}'),
                                  ("reports_trash", "archived.txt", "archived"), ("exports", "export.txt", "export"),
                                  ("download_cache", "cached.txt", "cache"), ("models", "model.pt", "weights")):
            path = self.root / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def create(self):
        return backup.create_workspace_backup(str(self.root))

    def tamper(self, archive_path, mutate, *, extra=None):
        with ZipFile(archive_path) as archive:
            payload = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(payload.pop("manifest.json"))
        mutate(manifest, payload)
        target = self.base / "tampered.zip"
        with ZipFile(target, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            for name, content in payload.items():
                archive.writestr(name, content)
            if extra:
                archive.writestr(*extra)
        return target

    def fingerprint(self):
        return {str(path.relative_to(self.root)): backup.file_digest(path)
                for folder in settings_store.APP_DATA_DIR_NAMES for path in (self.root / folder).rglob("*")
                if path.is_file() and not path.name.endswith(("-wal", "-shm"))}

    def test_complete_backup_is_verified_and_excludes_secrets_cache_weights_and_recursive_backups(self):
        package = self.create()
        details = backup.inspect_workspace_backup(package)
        self.assertEqual(details["manifest"]["counts"]["patients"], 2)
        self.assertEqual(details["manifest"]["counts"]["cases"], 1)
        self.assertEqual(details["manifest"]["counts"]["history"], 1)
        self.assertEqual(details["manifest"]["counts"]["conversations"], 1)
        with ZipFile(package) as archive:
            names = archive.namelist()
            self.assertIn("data/cases_trash/case_trash.json", names)
            self.assertIn("data/reports_trash/archived.txt", names)
            self.assertIn("data/exports/export.txt", names)
            self.assertFalse(any("download_cache" in name or "/models/" in name or "/backups/" in name for name in names))
            self.assertFalse(any(self.settings.api_key.encode() in archive.read(name) for name in names))
            self.assertFalse(any(name.endswith(("-wal", "-shm", ".tmp")) for name in names))
        second = self.create()
        self.assertEqual(details["manifest"]["counts"], backup.inspect_workspace_backup(second)["manifest"]["counts"])

    def test_restore_preserves_pixels_review_counts_and_relative_report_keys_without_changing_source(self):
        package = self.create()
        before = self.fingerprint()
        config_before = self.config.read_bytes()
        target = self.base / "restored"
        result = backup.restore_workspace_backup(package, target, str(self.root))
        self.assertTrue(Path(result["safety_backup"]).is_file())
        self.assertEqual(result["counts"], backup.inspect_workspace_backup(package)["manifest"]["counts"])
        record = json.loads((target / "cases" / self.case_name).read_text(encoding="utf-8"))
        item = load_case_snapshot(str(target), record, "personal-self")
        self.assertEqual(item["result"]["original"].tobytes(), self.state[0]["result"]["original"].tobytes())
        self.assertEqual(len(item["result"]["detections"]), 1)
        self.assertEqual(len(item["result"]["raw_detections"]), 2)
        self.assertEqual(item["result"]["review_status"], "modified")
        self.assertEqual(item["result"]["model_path"], "C:/models/evidence.pt")
        history = list_history_records(str(target))[0]
        self.assertTrue(history["report_path"].startswith("reports/"))
        self.assertEqual(before, self.fingerprint())
        self.assertEqual(config_before, self.config.read_bytes())
        self.assertEqual(maintenance.restart_target(), "")

    def test_activation_restores_preferences_preserves_machine_settings_and_blocks_stale_writers(self):
        package = self.create()
        current = replace(self.settings, custom_prompt="本机的新提示词", api_key="local-current-secret",
                          base_url="https://local.example/v1", primary_model_path="C:/local/model.pt")
        settings_store.save_settings(current, migrate_data=False)
        target = self.base / "active-restored"
        before = self.fingerprint()
        result = backup.restore_workspace_backup(package, target, str(self.root), activate=True)
        restored = settings_store.load_settings()
        self.assertEqual(restored.custom_prompt, self.settings.custom_prompt)
        self.assertEqual(restored.api_key, current.api_key)
        self.assertEqual(restored.base_url, current.base_url)
        self.assertEqual(restored.primary_model_path, current.primary_model_path)
        self.assertEqual(Path(restored.storage_dir), target)
        self.assertTrue(result["restart_required"])
        for action in (lambda: settings_store.save_settings(current, migrate_data=False),
                       lambda: append_history_records(self.state, str(self.root)),
                       lambda: save_conversation([], str(self.root)),
                       lambda: WorkspaceStore(str(self.root)).initialize()):
            with self.assertRaises(maintenance.MaintenanceError):
                action()
        with self.assertRaises(app.gr.Error):
            app.save_case_record(self.state, "fixture.png", "old", "", str(self.root), "personal-self")
        self.assertEqual(before, self.fingerprint())

    def test_corrupted_file_is_rejected_before_safety_backup_or_target_publish(self):
        package = self.create()
        def corrupt(manifest, files):
            name = next(name for name in files if name.startswith("data/conversations/"))
            files[name] += b"tampered"
        bad = self.tamper(package, corrupt)
        before = self.fingerprint()
        count = len(list((self.root / "backups").glob("*.zip")))
        with self.assertRaises(backup.BackupError):
            backup.restore_workspace_backup(bad, self.base / "corrupt-restored", str(self.root))
        self.assertFalse((self.base / "corrupt-restored").exists())
        self.assertEqual(before, self.fingerprint())
        self.assertEqual(count, len(list((self.root / "backups").glob("*.zip"))))

    def test_path_traversal_reserved_names_absolute_paths_and_case_collisions_are_rejected(self):
        package = self.create()
        for key in ("../outside.txt", "C:/outside.txt", "data/cases/CON.txt", "data/cases/a./bad.txt",
                    "data/cases/foo\\bar.json", "data/cases/Case_Trash.json"):
            def mutate(manifest, files, key=key):
                files[key] = b"x"
                manifest["files"][key] = {"size": 1, "sha256": hashlib.sha256(b"x").hexdigest()}
                if key.endswith("Case_Trash.json"):
                    other = key.replace("Case_Trash", "case_trash")
                    files[other] = b"x"
                    manifest["files"][other] = manifest["files"][key]
            with self.subTest(key=key), self.assertRaises(backup.BackupError):
                backup.inspect_workspace_backup(self.tamper(package, mutate))
        self.assertFalse((self.base / "outside.txt").exists())

    def test_duplicate_members_and_symlinks_are_rejected(self):
        package = self.create()
        duplicate = self.tamper(package, lambda manifest, files: None, extra=("preferences.json", b"{}"))
        with self.assertRaises(backup.BackupError):
            backup.inspect_workspace_backup(duplicate)
        link = ZipInfo("data/cases/link")
        link.create_system = 3
        link.external_attr = (0o120777 << 16)
        with self.assertRaises(backup.BackupError):
            backup.inspect_workspace_backup(self.tamper(package, lambda manifest, files: None, extra=(link, b"target")))

    def test_future_versions_wrong_counts_and_forbidden_preferences_are_rejected(self):
        package = self.create()
        for field, value in (("backup_version", 999), ("database_version", 999), ("contains_api_key", True), ("counts", {})):
            with self.subTest(field=field), self.assertRaises(backup.BackupError):
                backup.inspect_workspace_backup(self.tamper(package, lambda manifest, files: manifest.update({field: value})))
        def inject(manifest, files):
            files["preferences.json"] = b'{"api_key":"secret"}'
            manifest["files"]["preferences.json"] = {"size": len(files["preferences.json"]),
                "sha256": hashlib.sha256(files["preferences.json"]).hexdigest()}
        with self.assertRaises(backup.BackupError):
            backup.inspect_workspace_backup(self.tamper(package, inject))

    def test_existing_and_nested_targets_are_never_overwritten(self):
        package = self.create()
        marker = self.base / "existing" / "keep.txt"
        marker.parent.mkdir()
        marker.write_text("keep")
        for target in (marker.parent, self.root, self.root / "child", self.base):
            with self.subTest(target=str(target)), self.assertRaises(backup.BackupError):
                backup.restore_workspace_backup(package, target, str(self.root))
        self.assertEqual(marker.read_text(), "keep")

    def test_config_publish_failure_keeps_original_config_and_removes_new_target(self):
        package = self.create()
        before = self.config.read_bytes()
        target = self.base / "failed-activation"
        with patch.object(settings_store, "save_settings", side_effect=OSError("disk failure")), self.assertRaises(backup.BackupError):
            backup.restore_workspace_backup(package, target, str(self.root), activate=True)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse(target.exists())
        self.assertEqual(maintenance.restart_target(), "")
        self.assertFalse(list(self.base.glob(".dental-restore-*")))

    def test_archive_digest_change_is_rejected_and_limits_are_enforced(self):
        package = self.create()
        with self.assertRaises(backup.BackupError):
            backup.restore_workspace_backup(package, self.base / "stale", str(self.root), expected_digest="0" * 64)
        with patch.object(backup, "MAX_TOTAL_BYTES", 10), self.assertRaises(backup.BackupError):
            backup.inspect_workspace_backup(package)

    def test_database_v1_migrates_only_the_restored_copy(self):
        database = self.root / backup.DATABASE_KEY
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("ALTER TABLE image_assets DROP COLUMN asset_role")
            connection.execute("DELETE FROM schema_migrations WHERE version = 2")
        package = self.create()
        self.assertEqual(backup.inspect_workspace_backup(package)["manifest"]["database_version"], 1)
        target = self.base / "migrated"
        backup.restore_workspace_backup(package, target, str(self.root))
        with closing(sqlite3.connect(target / backup.DATABASE_KEY)) as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 2)
            self.assertIn("asset_role", [row[1] for row in connection.execute("PRAGMA table_info(image_assets)")])
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 1)

    def test_image_database_digest_is_checked_even_when_archive_manifest_matches(self):
        package = self.create()
        def corrupt(manifest, files):
            key = next(key for key in files if key.endswith("original.png"))
            files[key] += b"changed-image"
            manifest["files"][key] = {"size": len(files[key]), "sha256": hashlib.sha256(files[key]).hexdigest()}
        with self.assertRaisesRegex(backup.BackupError, "影像资产"):
            backup.inspect_workspace_backup(self.tamper(package, corrupt))

    def test_backup_publish_failure_leaves_no_partial_archive(self):
        original_replace = Path.replace
        def fail_publish(path, target):
            if path.name == "package.zip":
                raise OSError("publish failure")
            return original_replace(path, target)
        with patch.object(Path, "replace", fail_publish), self.assertRaises(OSError):
            self.create()
        self.assertFalse(list((self.root / "backups").iterdir()))

    def test_restore_publish_and_migration_failures_keep_source_untouched(self):
        package = self.create()
        before = self.fingerprint()
        config_before = self.config.read_bytes()
        target = self.base / "failed-publish"
        original_rename = Path.rename
        def fail_publish(path, destination):
            if Path(destination) == target:
                raise OSError("publish failure")
            return original_rename(path, destination)
        with patch.object(Path, "rename", fail_publish), self.assertRaises(backup.BackupError):
            backup.restore_workspace_backup(package, target, str(self.root), activate=True)
        with patch.object(WorkspaceStore, "initialize", side_effect=sqlite3.OperationalError("migration failure")), self.assertRaises(backup.BackupError):
            backup.restore_workspace_backup(package, target, str(self.root), activate=True)
        self.assertFalse(target.exists())
        self.assertFalse(list(self.base.glob(".dental-restore-*")))
        self.assertEqual(before, self.fingerprint())
        self.assertEqual(config_before, self.config.read_bytes())
        self.assertEqual(maintenance.restart_target(), "")

    def test_invalid_date_and_executable_database_objects_are_rejected(self):
        package = self.create()
        with self.assertRaises(backup.BackupError):
            backup.inspect_workspace_backup(self.tamper(package, lambda manifest, files: manifest.update(created_at="invalid")))
        with closing(sqlite3.connect(self.root / backup.DATABASE_KEY)) as connection, connection:
            connection.execute("CREATE TRIGGER unexpected AFTER INSERT ON patients BEGIN SELECT 1; END")
        with self.assertRaisesRegex(backup.BackupError, "数据库对象"):
            self.create()

    def test_ui_activation_requires_confirmation_and_returns_restart_banner(self):
        package = self.create()
        validated = validate_workspace_backup_ui(str(package), str(self.root))[0]
        target = self.base / "ui-restored"
        rejected = restore_workspace_backup_ui(str(package), str(target), False, validated, str(self.root))
        self.assertIn("勾选", rejected[0])
        self.assertFalse(target.exists())
        result = restore_workspace_backup_ui(str(package), str(target), True, validated, str(self.root))
        self.assertIn("已恢复", result[0])
        self.assertIn("重新启动", result[7]["value"])
        self.assertTrue(result[7]["visible"])
        self.assertFalse(result[8]["interactive"])
        self.assertEqual(Path(settings_store.load_settings().storage_dir), target)

    def test_shared_barrier_blocks_writes_until_consistent_backup_is_published(self):
        entered, release, attempted, written = Event(), Event(), Event(), Event()
        real_details = backup._database_details
        def paused_details(root):
            if not entered.is_set():
                entered.set()
                if not release.wait(10):
                    raise AssertionError("backup barrier timed out")
            return real_details(root)
        def writer():
            attempted.set()
            save_conversation([{"role": "assistant", "content": "after snapshot"}], str(self.root), patient_id="personal-self")
            written.set()
        with patch.object(backup, "_database_details", side_effect=paused_details), ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(self.create)
            self.assertTrue(entered.wait(10))
            other = pool.submit(writer)
            try:
                self.assertTrue(attempted.wait(5))
                self.assertFalse(written.wait(0.2))
            finally:
                release.set()
            package = future.result(10)
            other.result(10)
        self.assertEqual(backup.inspect_workspace_backup(package)["manifest"]["counts"]["conversations"], 1)
        self.assertTrue(written.is_set())

    def test_ui_requires_local_verified_confirmed_restore_and_handles_stale_settings(self):
        with app.gr.Blocks():
            controls = build_backup_controls()
        self.assertFalse(controls.restore.interactive)
        package = self.create()
        output = validate_workspace_backup_ui(str(package), str(self.root))
        self.assertTrue(output[2]["interactive"])
        settings_store.save_settings(replace(self.settings, show_summary=True), migrate_data=False)
        target = self.base / "ui-stale"
        result = restore_workspace_backup_ui(str(package), str(target), True, output[0], str(self.root))
        self.assertIn("重新校验", result[0])
        self.assertFalse(target.exists())
        with self.assertRaises(app.gr.Error):
            create_workspace_backup_ui(str(self.root), SimpleNamespace(client=SimpleNamespace(host="198.51.100.7")))


if __name__ == "__main__":
    unittest.main()
