"""Password login with bounded pre-session CSRF and source/global failure limits."""
from collections import deque
import hashlib
import math
import secrets
import time
from .session_store import SessionStore


class LoginRateLimited(ValueError):
    def __init__(self, retry_after):
        self.retry_after = max(1, math.ceil(retry_after))
        super().__init__("Login rate limit reached")


class PreSessionInvalid(ValueError):
    pass


class LoginFailed(ValueError):
    pass


class LoginService:
    def __init__(self, passwords, *, sessions=None, clock=time.monotonic):
        self.passwords = passwords
        self.sessions = sessions or SessionStore(clock=clock)
        self.clock = clock
        self._pre_sessions = {}
        self._failures = deque()

    def change_password(self, current_password, new_password):
        """For the trusted host maintenance controller, never an ordinary HTTP business write."""
        with self.sessions.security_guard():
            self.passwords.change(current_password, new_password)
            self.sessions.revoke_all()
            self._pre_sessions.clear()
            self._failures.clear()

    def _purge(self):
        current = self.clock()
        self._pre_sessions = {key: value for key, value in self._pre_sessions.items() if current < value[1]}
        while self._failures and self._failures[0][0] <= current - 60:
            self._failures.popleft()

    def bootstrap(self):
        with self.sessions.security_guard():
            self._purge()
            if len(self._pre_sessions) >= 1024:
                raise LoginRateLimited(min(value[1] for value in self._pre_sessions.values()) - self.clock())
            cookie, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self._pre_sessions[hashlib.sha256(cookie.encode()).hexdigest()] = (csrf, self.clock() + 300)
            return cookie, csrf

    def login(self, cookie, csrf, password, source):
        with self.sessions.security_guard():
            self._purge()
            if not isinstance(cookie, str) or len(cookie) > 256:
                raise PreSessionInvalid("Pre-session required")
            key = hashlib.sha256(cookie.encode()).hexdigest()
            pre = self._pre_sessions.get(key)
            if pre is None or not isinstance(csrf, str) or len(csrf) > 256 or not csrf.isascii() or not secrets.compare_digest(pre[0], csrf):
                raise PreSessionInvalid("Pre-session CSRF mismatch")
            same_source = [stamp for stamp, origin in self._failures if origin == source]
            waits = []
            if len(self._failures) >= 30:
                waits.append(self._failures[0][0] + 60 - self.clock())
            if len(same_source) >= 5:
                waits.append(same_source[0] + 60 - self.clock())
            if waits:
                raise LoginRateLimited(max(waits))
            owner = self.passwords.authenticate(password)
            if owner is None:
                self._failures.append((self.clock(), source))
                raise LoginFailed("Credentials rejected")
            issued = self.sessions.issue(owner)
            del self._pre_sessions[key]
            return issued
