from contextlib import closing
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_review_store import ReviewStoreTests
from src.dental_detection import workspace_backup as backup
from src.dental_detection.review_store import ReviewStore


class ReviewBackupTests(ReviewStoreTests):
    def test_bi30_v3_backup_restore_preserves_review(self):
        draft = self.store.sync(self.owner, self.request())
        self.store.commit(self.owner, self.raw.raw_version,
                          expected_draft_revision=draft.draft_revision,
                          epoch=1, publish=lambda connection, result: True)
        self.box["category"] = "Impacted"
        draft = self.store.sync(self.owner, self.request(draft.draft_revision))
        def records(database):
            with closing(sqlite3.connect(database)) as connection:
                return {name: connection.execute(f"SELECT * FROM {name}").fetchall()
                        for name in backup.REVIEW_TABLE_NAMES}
        before = records(self.store.database)
        archive = backup.create_workspace_backup(str(self.root))
        # Keep the restored copy inside a separately managed temporary directory.
        with TemporaryDirectory() as destination:
            target = Path(destination) / "restored"
            result = backup.restore_workspace_backup(archive, target, str(self.root))
            restored = ReviewStore(target)
            self.assertEqual(records(restored.database), before)
            self.assertEqual(records(self.store.database), before)
            self.assertEqual(restored.raw(self.owner, self.raw.raw_version), self.raw)
            self.assertEqual(restored.draft(self.owner, self.raw.raw_version), draft)
            for name in backup.REVIEW_TABLE_NAMES:
                self.assertEqual(result["counts"][name], 1)
            self.assertFalse(result["restart_required"])

    def test_bi31_v3_activation_rejected_before_side_effects(self):
        archive = backup.create_workspace_backup(str(self.root))
        target = self.root.parent / (self.root.name + "-forbidden")
        with patch.object(backup, "create_workspace_backup") as safety, \
                patch.object(backup.settings_store, "save_settings") as save:
            with self.assertRaisesRegex(backup.BackupError, "旧界面不能激活"):
                backup.restore_workspace_backup(archive, target, str(self.root), activate=True)
            safety.assert_not_called()
            save.assert_not_called()
        self.assertFalse(target.exists())
