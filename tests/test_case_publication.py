from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch
from test_review_store import ReviewStoreTests
from src.dental_detection import case_schema
from src.dental_detection.case_publication import publish_review_case
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class CasePublicationTests(ReviewStoreTests):
    def test_bi40_publish_update_and_backup_restore(self):
        draft = self.store.sync(self.owner, self.request())
        first = self.store.commit(self.owner, self.raw.raw_version,
            expected_draft_revision=draft.draft_revision, epoch=1, publish=lambda connection, result: True)
        migration = case_schema.migrate_case_workspace(self.root)
        self.assertTrue(migration.migrated)
        self.assertTrue(migration.backup.is_file())
        self.assertFalse(case_schema.migrate_case_workspace(self.root).migrated)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT revision_id FROM case_results").fetchone()[0], first.revision.revision_id)
        self.box["category"] = "Impacted"
        draft = self.store.sync(self.owner, self.request(draft.draft_revision))
        second = self.store.commit(self.owner, self.raw.raw_version,
            expected_draft_revision=draft.draft_revision, epoch=1, publish=publish_review_case)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM saved_cases").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT revision_id FROM case_results").fetchone()[0], second.revision.revision_id)
            self.assertIsNotNone(connection.execute("SELECT 1 FROM review_revisions WHERE revision_id=?", (first.revision.revision_id,)).fetchone())
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as destination:
            target = Path(destination) / "restored"
            result = restore_workspace_backup(archive, target, str(self.root))
            self.assertEqual(result["counts"]["saved_cases"], 1)
            self.assertEqual(result["counts"]["case_results"], 1)
            with closing(sqlite3.connect(target / "workspace/workspace.sqlite3")) as connection:
                self.assertEqual(connection.execute("SELECT revision_id FROM case_results").fetchone()[0], second.revision.revision_id)

    def test_bi41_case_migration_failure_rolls_back(self):
        statements = (*case_schema.CASE_DDL[:2], "INVALID SQL")
        with patch.object(case_schema, "CASE_DDL", statements):
            with self.assertRaises(sqlite3.Error):
                case_schema.migrate_case_workspace(self.root)
        with closing(sqlite3.connect(self.store.database)) as connection:
            self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 3)
            self.assertIsNone(connection.execute("SELECT 1 FROM sqlite_master WHERE name='saved_cases'").fetchone())
            self.assertIsNone(connection.execute("SELECT 1 FROM sqlite_master WHERE name='review_revision_context'").fetchone())
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
