"""Single-process editing lease with transaction-wide fencing."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from threading import RLock
import time

from .schemas.session import LeaseState


class LeaseConflict(ValueError):
    pass


@dataclass(frozen=True)
class LeaseIdentity:
    session_id: str
    owner_id: str
    tab_id: str


class EditLease:
    def __init__(self, session_valid, *, clock=time.monotonic, utc_now=lambda: datetime.now(timezone.utc), lock=None):
        self._session_valid = session_valid
        self._clock = clock
        self._utc_now = utc_now
        self._lock = lock if lock is not None else RLock()
        self._holder = None
        self._epoch = 0
        self._deadline = 0.0

    def _authenticate(self, identity):
        if not all((identity.session_id, identity.owner_id, identity.tab_id)) or self._session_valid(identity.session_id, identity.owner_id) is not True:
            raise PermissionError("Valid session required")

    def _active(self):
        return self._holder is not None and self._clock() < self._deadline and self._session_valid(
            self._holder.session_id, self._holder.owner_id) is True

    def _state(self, identity):
        active = self._active()
        return LeaseState(writable=active and self._holder == identity, epoch=self._epoch,
            expires_at=self._utc_now() + timedelta(seconds=max(0, self._deadline - self._clock())) if active else None)

    def state(self, identity):
        with self._lock:
            self._authenticate(identity)
            return self._state(identity)

    def acquire(self, identity):
        with self._lock:
            self._authenticate(identity)
            if self._active() and self._holder != identity:
                raise LeaseConflict("Another tab holds the editing lease")
            if not self._active():
                self._epoch += 1
                self._holder = identity
            self._deadline = self._clock() + 45
            return self._state(identity)

    def _check(self, identity, epoch):
        self._authenticate(identity)
        if not self._active() or self._holder != identity or self._epoch != epoch:
            raise LeaseConflict("Editing lease expired or changed")

    def heartbeat(self, identity, epoch):
        with self._lock:
            self._check(identity, epoch)
            self._deadline = self._clock() + 45
            return self._state(identity)

    def release(self, identity, epoch):
        with self._lock:
            self._check(identity, epoch)
            self._holder = None
            self._deadline = 0.0
            return self._state(identity)

    def takeover(self, identity, *, confirmed):
        with self._lock:
            self._authenticate(identity)
            if confirmed is not True:
                raise PermissionError("Explicit takeover confirmation required")
            self._epoch += 1
            self._holder = identity
            self._deadline = self._clock() + 45
            return self._state(identity)

    @contextmanager
    def fenced_write(self, identity, epoch):
        """Hold this guard until the database transaction has committed or rolled back."""
        with self._lock:
            self._check(identity, epoch)
            yield

    def authorizer(self, identity, epoch):
        """Use only inside fenced_write; this callback alone is not a transaction fence."""
        def authorize(connection, context):
            with self._lock:
                self._check(identity, epoch)
                return (connection.in_transaction and context.owner_id == identity.owner_id
                        and context.epoch == epoch and context.action in {"sync", "commit", "discard", "restore"})
        return authorize
