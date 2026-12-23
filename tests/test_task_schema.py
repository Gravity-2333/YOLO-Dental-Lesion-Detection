from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_review_store import ReviewStoreTests
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
from src.dental_detection import task_schema
from src.dental_detection import workspace_backup as backup


def contents(database):
    with closing(sqlite3.connect(database)) as connection:
        names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: connection.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall() for name in names}


class TaskSchemaTests(ReviewStoreTests):
    def setUp(self):
        super().setUp()
        draft = self.store.sync(self.owner, self.request())
        self.store.commit(self.owner, self.raw.raw_version,
                          expected_draft_revision=draft.draft_revision, epoch=1,
                          publish=lambda connection, result: True)
        migrate_case_workspace(self.root)
        migrate_legacy_source_workspace(self.root)

    def test_bi56_task_migration_and_restore_preserve_records(self):
        before = contents(self.store.database)
        result = task_schema.migrate_task_workspace(self.root)
        self.assertTrue(result.migrated)
        self.assertTrue(result.backup.is_file())
        self.assertFalse(task_schema.migrate_task_workspace(self.root).migrated)
        after = contents(self.store.database)
        for table, rows in before.items():
            self.assertEqual(after[table][:len(rows)], rows)
        with closing(sqlite3.connect(self.store.database)) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            task, owner, patient = connection.execute(
                "SELECT id,owner_user_id,patient_id FROM detection_tasks").fetchone()
            image = connection.execute("SELECT id FROM image_assets").fetchone()[0]
            connection.execute("UPDATE detection_tasks SET status='interrupted' WHERE id=?", (task,))
            connection.execute("INSERT INTO task_controls VALUES (?,?,?,'{}',0,NULL)", (task, owner, "historical-session"))
            connection.execute("INSERT INTO task_items(task_id,owner_user_id,patient_id,ordinal,upload_id,image_id,status) VALUES (?,?,?,0,'upload',?,'interrupted')", (task, owner, patient, image))
            connection.execute("INSERT INTO idempotency_records VALUES (?,?,'detect','key',?,'{}',?,?)",
                               (owner, "historical-session", "a" * 64, "2026-10-17T00:00:00Z", "2026-10-18T00:00:00Z"))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            connection.commit()
        expected = contents(self.store.database)
        archive = backup.create_workspace_backup(str(self.root))
        with TemporaryDirectory() as destination:
            target = Path(destination) / "restored"
            restored = backup.restore_workspace_backup(archive, target, str(self.root), activate=False)
            self.assertEqual(contents(target / "workspace/workspace.sqlite3"), expected)
            for table in task_schema.TASK_TABLES:
                self.assertEqual(restored["counts"][table], 1)

    def test_bi57_rebuild_failure_restores_original_schema_and_rows(self):
        before = contents(self.store.database)
        with closing(sqlite3.connect(self.store.database)) as connection:
            schema = connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name").fetchall()
        with patch.object(task_schema, "now", side_effect=RuntimeError("injected after rebuild")):
            with self.assertRaisesRegex(RuntimeError, "injected after rebuild"):
                task_schema.migrate_task_workspace(self.root)
        self.assertEqual(contents(self.store.database), before)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name").fetchall(), schema)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
