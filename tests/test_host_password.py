import json
import os
import faulthandler
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from test_password_change import PasswordChangeTests
from src.dental_detection.edit_lease import LeaseIdentity
from src.dental_detection.host_control import HostControlService
from src.dental_detection.host_control_client import submit, result
from src.dental_detection.host_control_files import control_folder
from src.dental_detection.host_password import protect_change
from src.dental_detection.login_service import LoginFailed, PreSessionInvalid
from src.dental_detection.login_service import LoginService
from src.dental_detection.password_store import PasswordStore


class HostPasswordTests(PasswordChangeTests):
    def setUp(self):
        # Preserve ACL-protected evidence instead of recursively removing it
        # through TemporaryDirectory under a restricted Windows test token.
        root = Path(__file__).resolve().parents[1] / 'artifacts/P4-03' / ('password-' + uuid4().hex)
        root.mkdir()
        self.path = root / 'password.json'
        self.passwords = PasswordStore(self.path)
        self.old, self.new = 'synthetic-old-password', 'synthetic-new-password'
        self.passwords.initialize('owner', self.old)
        self.service = LoginService(self.passwords)
        faulthandler.dump_traceback_later(45)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)

    def test_bi123_private_mailbox_change_replay_and_revocation(self):
        first, second = self.login(self.old), self.login(self.old)
        holder = LeaseIdentity(first.session_id, 'owner', 'tab')
        epoch = self.service.sessions.leases.acquire(holder).epoch
        pre, csrf = self.service.bootstrap()
        root = self.path.parent / 'workspace'
        root.mkdir()
        with patch.dict(os.environ, LOCALAPPDATA=str(self.path.parent / 'profile')), \
                patch('src.dental_detection.workspace_maintenance._restart_target', ''):
            host = HostControlService(root, owner_id='owner', login_service=self.service)
            host.start()
            try:
                request_id = uuid4().hex
                operation = protect_change(self.old, self.new, host.run_id, request_id)
                reply = submit(root, operation, request_id=request_id, expected_run_id=host.run_id, timeout=20)
                self.assertEqual(reply['status'], 'succeeded', reply)
                self.assertTrue(reply['result']['sessions_revoked'])
                changed = self.path.read_bytes()
                self.assertEqual(submit(root, operation, request_id=request_id,
                    expected_run_id=host.run_id, timeout=20), reply)
                self.assertEqual(result(root, host.run_id, request_id), reply)
                self.assertEqual(self.path.read_bytes(), changed)
                folder = control_folder(root, host.run_id)
                for path in folder.glob('*.json'):
                    text = path.read_text(encoding='utf-8')
                    self.assertNotIn(self.old, text)
                    self.assertNotIn(self.new, text)
                    json.loads(text)
                self.assertFalse(self.service.sessions.valid(first.session_id, 'owner'))
                self.assertFalse(self.service.sessions.valid(second.session_id, 'owner'))
                with self.assertRaises(PermissionError):
                    with self.service.sessions.leases.fenced_write(holder, epoch):
                        self.fail('Old editing lease remained valid')
                with self.assertRaises(PreSessionInvalid):
                    self.service.login(pre, csrf, self.new, 'local-test')
                with self.assertRaises(LoginFailed):
                    self.login(self.old)
                self.assertTrue(self.service.sessions.valid(self.login(self.new).session_id, 'owner'))
            finally:
                host.close()
