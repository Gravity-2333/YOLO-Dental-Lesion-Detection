from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from src.dental_detection import review_schema
from src.dental_detection.workspace_store import WorkspaceStore, WorkspaceError
from src.dental_detection.workspace_backup import inspect_workspace_backup


class ReviewMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = WorkspaceStore(self.root)
        self.owner = self.store.create_user("owner", "owner")
        self.patient = self.store.create_patient(self.owner.id, "patient")

    def test_bi25_upgrade_repeat_and_legacy_rejection(self):
        result = review_schema.migrate_review_workspace(self.root)
        self.assertTrue(result.migrated)
        details = inspect_workspace_backup(result.backup)
        self.assertTrue(details["manifest"]["files"])
        with closing(sqlite3.connect(self.store.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 3)
            self.assertEqual(connection.execute("SELECT display_name FROM patients WHERE id=?", (self.patient.id,)).fetchone()[0], "patient")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_drafts").fetchone()[0], 0)
        repeated = review_schema.migrate_review_workspace(self.root)
        self.assertFalse(repeated.migrated)
        self.assertEqual(len(list((self.root / "backups").glob("*.zip"))), 1)
        with self.assertRaises(WorkspaceError):
            self.store.create_patient(self.owner.id, "must not write")

    def test_bi26_failed_ddl_rolls_back(self):
        def fail(connection):
            connection.execute(review_schema.DDL[0])
            connection.execute(review_schema.DDL[2])
            raise RuntimeError("injected DDL failure")
        with patch.object(review_schema, "_apply_schema", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                review_schema.migrate_review_workspace(self.root)
        with closing(sqlite3.connect(self.store.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 2)
            self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='raw_results'").fetchone())
            self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='review_task_context'").fetchone())
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM patients").fetchone()[0], 1)
        backups = list((self.root / "backups").glob("*.zip"))
        self.assertEqual(len(backups), 1)
        inspect_workspace_backup(backups[0])
