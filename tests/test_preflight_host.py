import hashlib
import os
from unittest.mock import patch

from test_task_api import TaskApiTests
from scripts.preflight_host import inspect_workspace
from src.dental_detection.launch_workspace import LaunchWorkspace


class PreflightHostTests(TaskApiTests):
    def test_bi121_workspace_probe_preserves_data_and_missing_control_directory(self):
        local = self.root / 'synthetic-profile'
        with self.store.connection() as connection:
            before = list(connection.iterdump())
        database_digest = hashlib.sha256(self.store.database.read_bytes()).hexdigest()
        password_before = self.passwords.path.read_bytes()
        with patch.dict(os.environ, LOCALAPPDATA=str(local)):
            self.assertIsNone(LaunchWorkspace(self.root).read(create_control=False))
            result = inspect_workspace(self.root, self.passwords.path)
        self.assertTrue(result['passed'])
        self.assertEqual(result['detail']['database_version'], 6)
        self.assertFalse(result['detail']['restored_selection'])
        self.assertEqual(result['detail']['selected'], str(self.root.resolve()))
        self.assertFalse(local.exists())
        self.assertFalse((self.root / '.api-writer.lock').exists())
        self.assertEqual(self.passwords.path.read_bytes(), password_before)
        self.assertEqual(hashlib.sha256(self.store.database.read_bytes()).hexdigest(), database_digest)
        with self.store.connection() as connection:
            self.assertEqual(list(connection.iterdump()), before)
