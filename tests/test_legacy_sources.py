from contextlib import closing
import json
import sqlite3
from unittest.mock import patch
from test_review_store import ReviewStoreTests
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection import legacy_source_schema
from src.dental_detection.legacy_sources import import_legacy_summary
from src.dental_detection.workspace_backup import create_workspace_backup, inspect_workspace_backup


class LegacySourceTests(ReviewStoreTests):
    def test_bi44_summary_preserved_without_fake_results(self):
        migrate_case_workspace(self.root)
        legacy_source_schema.migrate_legacy_source_workspace(self.root)
        self.assertFalse(legacy_source_schema.migrate_legacy_source_workspace(self.root).migrated)
        with self.store.connection() as connection:
            patient = connection.execute("SELECT patient_id FROM raw_results").fetchone()[0]
        data = dict(case_id="旧编号", owner_user_id=self.owner, patient_id=patient,
                    created_at="2020-01-02 03:04", note="旧备注", detections=[])
        source = import_legacy_summary(self.store, self.owner, data)
        self.assertEqual(import_legacy_summary(self.store, self.owner, data), source)
        with self.store.connection() as connection:
            row = connection.execute("SELECT payload_json,published_case_id FROM legacy_case_sources").fetchone()
            self.assertEqual(json.loads(row[0]), data)
            self.assertIsNone(row[1])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions").fetchone()[0], 0)
        archive = create_workspace_backup(str(self.root))
        details = inspect_workspace_backup(archive)
        self.assertEqual(details["manifest"]["counts"]["legacy_case_sources"], 1)

    def test_bi45_source_migration_failure_rolls_back(self):
        migrate_case_workspace(self.root)
        with patch.object(legacy_source_schema, "now", side_effect=RuntimeError("injected after DDL")):
            with self.assertRaisesRegex(RuntimeError, "injected after DDL"):
                legacy_source_schema.migrate_legacy_source_workspace(self.root)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 4)
            self.assertIsNone(connection.execute("SELECT 1 FROM sqlite_master WHERE name='legacy_case_sources'").fetchone())
