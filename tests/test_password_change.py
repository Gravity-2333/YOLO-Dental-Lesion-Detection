from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.login_service import LoginService, PreSessionInvalid, LoginFailed
from src.dental_detection.edit_lease import LeaseIdentity


class PasswordChangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "password.json"
        self.passwords = PasswordStore(self.path)
        self.old = "synthetic-old-password"
        self.new = "synthetic-new-password"
        self.passwords.initialize("owner", self.old)
        self.service = LoginService(self.passwords)

    def login(self, password):
        cookie, csrf = self.service.bootstrap()
        return self.service.login(cookie, csrf, password, "local-test")

    def test_bi53_change_revokes_sessions_and_pre_sessions(self):
        first, second = self.login(self.old), self.login(self.old)
        holder = LeaseIdentity(first.session_id, "owner", "tab")
        epoch = self.service.sessions.leases.acquire(holder).epoch
        pre, csrf = self.service.bootstrap()
        self.service.change_password(self.old, self.new)
        self.assertFalse(self.service.sessions.valid(first.session_id, "owner"))
        self.assertFalse(self.service.sessions.valid(second.session_id, "owner"))
        with self.assertRaises(PermissionError):
            with self.service.sessions.leases.fenced_write(holder, epoch):
                self.fail("revoked lease allowed")
        with self.assertRaises(PreSessionInvalid):
            self.service.login(pre, csrf, self.new, "local-test")
        with self.assertRaises(LoginFailed):
            self.login(self.old)
        issued = self.login(self.new)
        self.assertTrue(self.service.sessions.valid(issued.session_id, "owner"))
        self.assertEqual(self.passwords.owner_id, "owner")

    def test_bi54_replace_failure_preserves_password_and_session(self):
        issued = self.login(self.old)
        before = self.path.read_bytes()
        with patch("src.dental_detection.password_store.os.replace", side_effect=OSError("injected replace failure")):
            with self.assertRaises(OSError):
                self.service.change_password(self.old, self.new)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.passwords.verify(self.old))
        self.assertTrue(self.service.sessions.valid(issued.session_id, "owner"))
        self.assertEqual(list(self.path.parent.glob("*.pending")), [])
