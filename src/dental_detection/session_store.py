"""Ephemeral server sessions. Call issue only after successful password verification."""
from dataclasses import dataclass, field
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import hashlib
import secrets
from threading import RLock
import time

from .edit_lease import EditLease
from .schemas.session import SessionState


@dataclass(frozen=True)
class IssuedSession:
    session_id: str
    owner_id: str
    token: str = field(repr=False)
    csrf_token: str = field(repr=False)


@dataclass
class _Session:
    session_id: str
    owner_id: str
    token_hash: str = field(repr=False)
    csrf_token: str = field(repr=False)
    idle_deadline: float
    absolute_deadline: float


class SessionStore:
    def __init__(self, *, clock=time.monotonic, utc_now=lambda: datetime.now(timezone.utc)):
        self._clock = clock
        self._utc_now = utc_now
        self._lock = RLock()
        self._sessions = {}
        self._tokens = {}
        # One reentrant lock orders revoke, lease takeover and complete write transactions.
        self.leases = EditLease(self.valid, clock=clock, utc_now=utc_now, lock=self._lock)

    @contextmanager
    def security_guard(self):
        with self._lock:
            yield

    def _active(self, session):
        return self._clock() < min(session.idle_deadline, session.absolute_deadline)

    def _remove(self, session):
        self._sessions.pop(session.session_id, None)
        self._tokens.pop(session.token_hash, None)

    def issue(self, owner):
        if not owner:
            raise ValueError("Session owner required")
        with self._lock:
            for session in list(self._sessions.values()):
                if not self._active(session):
                    self._remove(session)
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            session_id = secrets.token_hex(16)
            token_hash = hashlib.sha256(token.encode()).hexdigest()
            session = _Session(session_id, owner, token_hash, csrf, self._clock() + 1800, self._clock() + 28800)
            self._sessions[session_id] = session
            self._tokens[token_hash] = session_id
            return IssuedSession(session_id, owner, token, csrf)

    def _lookup(self, token):
        if not isinstance(token, str) or not token or len(token) > 256:
            raise PermissionError("Valid session required")
        session_id = self._tokens.get(hashlib.sha256(token.encode()).hexdigest())
        session = self._sessions.get(session_id)
        if session is None or not self._active(session):
            raise PermissionError("Valid session required")
        return session

    def authenticate(self, token):
        with self._lock:
            session = self._lookup(token)
            # Do not expose CSRF or the cookie token in the authenticated identity.
            return session.session_id, session.owner_id

    def csrf_for_session(self, token):
        with self._lock:
            return self._lookup(token).csrf_token

    def valid(self, session_id, owner):
        with self._lock:
            session = self._sessions.get(session_id)
            return session is not None and session.owner_id == owner and self._active(session)

    def _csrf(self, session, token):
        if not isinstance(token, str) or len(token) > 256 or not token.isascii() or not secrets.compare_digest(session.csrf_token, token):
            raise PermissionError("CSRF verification failed")

    def state(self, token):
        with self._lock:
            session = self._lookup(token)
            current = self._clock()
            wall = self._utc_now()
            return SessionState(authenticated=True,
                expires_at=wall + timedelta(seconds=min(session.idle_deadline, session.absolute_deadline) - current),
                absolute_expires_at=wall + timedelta(seconds=session.absolute_deadline - current))

    def refresh(self, token, csrf_token):
        with self._lock:
            session = self._lookup(token)
            self._csrf(session, csrf_token)
            session.idle_deadline = min(self._clock() + 1800, session.absolute_deadline)
            return self.state(token)

    def check_write(self, token, csrf_token):
        with self._lock:
            session = self._lookup(token)
            self._csrf(session, csrf_token)
            return session.session_id, session.owner_id

    def logout(self, token, csrf_token):
        with self._lock:
            session = self._lookup(token)
            self._csrf(session, csrf_token)
            self._remove(session)

    def revoke_all(self):
        with self._lock:
            self._sessions.clear()
            self._tokens.clear()
