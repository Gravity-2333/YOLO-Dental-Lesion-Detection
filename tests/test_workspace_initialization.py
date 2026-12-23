import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from src.dental_detection.password_store import PasswordStore
from src.dental_detection.review_store import ReviewStore
from src.dental_detection.workspace_initialization import initialize_workspace
from scripts.preflight_host import inspect_workspace


class WorkspaceInitializationTests(unittest.TestCase):
    def test_bi122_new_workspace_owner_and_readonly_preflight(self):
        with TemporaryDirectory() as temporary:
            parent = Path(temporary)
            target = parent / 'new-workspace'
            passwords = PasswordStore(parent / 'security/password.json')
            passwords.initialize(uuid4().hex, 'synthetic-initialization-password')
            password_before = passwords.path.read_bytes()
            with patch.dict(os.environ, LOCALAPPDATA=str(parent / 'private-profile')):
                result = initialize_workspace(target, passwords)
                self.assertEqual(result['database_version'], 13)
                self.assertFalse(result['activated'])
                self.assertTrue(inspect_workspace(target, passwords.path)['passed'])
                with ReviewStore(target).connection() as connection:
                    self.assertEqual([row[0] for row in connection.execute('SELECT id FROM users')], [passwords.owner_id])
                    for table in ('patients', 'detection_tasks', 'image_assets', 'raw_results', 'saved_cases'):
                        self.assertEqual(connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0)
                    before = list(connection.iterdump())
                with self.assertRaises(FileExistsError):
                    initialize_workspace(target, passwords)
                with ReviewStore(target).connection() as connection:
                    self.assertEqual(list(connection.iterdump()), before)
            self.assertEqual(passwords.path.read_bytes(), password_before)
            self.assertFalse((parent / 'private-profile').exists())
            self.assertFalse((target / '.api-writer.lock').exists())
