from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from test_legacy_snapshot_import import LegacySnapshotImportTests
from src.dental_detection.legacy_migration import migrate_legacy_copy


class LegacyMigrationTests(LegacySnapshotImportTests):
    def prepare_source(self, *, unknown=False):
        snapshot = self.snapshot()
        snapshot.update(case_id="OLD-CASE-001", note="原始备注", created_at="2026-01-02T03:04:05")
        snapshot["model_results"][0]["review_history"] = [{"action": "confirm", "at": "2026-01-02T03:04:05", "before": {}, "after": {}}]
        if unknown:
            snapshot["model_results"][0]["weights_sha256"] = "0" * 64
        path = self.root / "cases/case_fixture.json"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        with closing(sqlite3.connect(self.store.database)) as connection:
            for table in ("review_drafts", "review_revisions", "raw_results"):
                connection.execute(f"DROP TABLE {table}")
            for index in ("review_task_context", "review_image_context"):
                connection.execute(f"DROP INDEX {index}")
            connection.execute("DELETE FROM schema_migrations WHERE version=3")
            connection.commit()
        return path

    def test_bi38_new_copy_migration_preserves_source(self):
        original = self.prepare_source()
        source_bytes = self.store.database.read_bytes()
        snapshot_bytes = original.read_bytes()
        with TemporaryDirectory() as destination:
            target = Path(destination) / "copy"
            report_path, report = migrate_legacy_copy(self.root, target, self.owner)
            self.assertEqual(report["status"], "completed")
            self.assertFalse(report["activated"])
            self.assertEqual(report["cases"][0]["status"], "imported")
            self.assertEqual(len(report["cases"][0]["revision_ids"]), 2)
            self.assertEqual(json.loads(report_path.read_text()), report)
            self.assertEqual((target / "cases/case_fixture.json").read_bytes(), snapshot_bytes)
            with closing(sqlite3.connect(target / "workspace/workspace.sqlite3")) as connection:
                self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 5)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases").fetchone()[0], 1)
                self.assertEqual({row[0] for row in connection.execute("SELECT revision_id FROM case_results")},
                                 set(report["cases"][0]["revision_ids"]))
                source = connection.execute("SELECT payload_json,published_case_id FROM legacy_case_sources").fetchone()
                self.assertEqual(json.loads(source[0]), json.loads(snapshot_bytes))
                self.assertIsNotNone(source[1])
        self.assertEqual(self.store.database.read_bytes(), source_bytes)
        self.assertEqual(original.read_bytes(), snapshot_bytes)

    def test_bi39_unresolved_model_retains_snapshot_and_reports_failure(self):
        original = self.prepare_source(unknown=True)
        before = original.read_bytes()
        with TemporaryDirectory() as destination:
            target = Path(destination) / "copy"
            _, report = migrate_legacy_copy(self.root, target, self.owner)
            self.assertEqual(report["status"], "completed_with_failures")
            self.assertEqual(report["cases"][0]["code"], "model_identity_unavailable")
            self.assertEqual((target / "cases/case_fixture.json").read_bytes(), before)
            with closing(sqlite3.connect(target / "workspace/workspace.sqlite3")) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 0)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases").fetchone()[0], 0)
