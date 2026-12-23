import unittest
from src.dental_detection.session_store import SessionStore


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.time = 0.0
        self.sessions = SessionStore(clock=lambda: self.time)
        self.issued = self.sessions.issue("owner")

    def test_ul20_idle_timeout(self):
        self.time = 1800.0
        with self.assertRaises(PermissionError):
            self.sessions.authenticate(self.issued.token)
        self.assertFalse(self.sessions.valid(self.issued.session_id, "owner"))

    def test_ul21_refresh_cannot_extend_absolute_timeout(self):
        for step in range(1, 29):
            self.time = step * 1000.0
            self.sessions.refresh(self.issued.token, self.issued.csrf_token)
        self.time = 28800.0
        with self.assertRaises(PermissionError):
            self.sessions.refresh(self.issued.token, self.issued.csrf_token)

    def test_ul22_csrf_from_another_session_rejected(self):
        second = self.sessions.issue("owner")
        with self.assertRaises(PermissionError):
            self.sessions.check_write(self.issued.token, second.csrf_token)
        self.assertEqual(self.sessions.authenticate(self.issued.token), (self.issued.session_id, "owner"))
        self.assertNotIn(self.issued.token, repr(self.issued))
        self.assertNotIn(self.issued.csrf_token, repr(self.issued))

    def test_ul23_revoke_all_invalidates_sessions(self):
        second = self.sessions.issue("owner")
        self.sessions.revoke_all()
        self.assertFalse(self.sessions.valid(self.issued.session_id, "owner"))
        self.assertFalse(self.sessions.valid(second.session_id, "owner"))
