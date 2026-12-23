from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.dental_detection.personal_workspace import ensure_personal_workspace
from src.dental_detection.settings_store import AiSettings
from src.dental_detection import workspace_backup as backup


class BackupCapacityTests(unittest.TestCase):
    def test_insufficient_space_rejects_before_snapshot_and_leaves_source_unchanged(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = ensure_personal_workspace(root)
            before = workspace.database_path.read_bytes()
            with patch.object(backup.shutil, "disk_usage", return_value=SimpleNamespace(free=0)), \
                    patch.object(backup.sqlite3, "connect", side_effect=AssertionError("must reject before snapshot")):
                with self.assertRaisesRegex(backup.BackupError, "空间不足"):
                    backup.create_workspace_backup(str(root), settings=AiSettings(storage_dir=str(root)))
            self.assertEqual(workspace.database_path.read_bytes(), before)
            self.assertEqual(list((root / "backups").iterdir()), [])
