"""Versioned advice writes share the authenticated lease, reads only the owner."""
import sqlite3
from uuid import uuid4

from .dependencies import WritePrincipal
from .errors import ApiError
from ..advice_store import AdviceConflict
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..review_store import ReviewNotFound, ReviewConflict
from ..services.task_worker import WorkerUnavailable
from ..workspace_maintenance import MaintenanceError


class AdviceBackend:
    def __init__(self, store, worker, engine, leases):
        if worker.store is not store or worker.engine is not engine:
            raise ValueError("Advice backend must share its worker store/engine")
        self.store, self.worker, self.engine, self.leases = store, worker, engine, leases

    @staticmethod
    def _call(operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except AdviceConflict as exc:
            raise ApiError(exc.code if exc.code in {"task_busy", "idempotency_conflict", "advice_version_conflict", "advice_state_conflict"} else "capability_unavailable") from exc
        except (ReviewConflict, WorkerUnavailable, OSError, sqlite3.Error) as exc:
            raise ApiError("capability_unavailable") from exc
        except ValueError as exc:
            raise ApiError("validation_error") from exc

    def _submit(self, principal, body, key):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        self.worker.require_available()
        advice = uuid4().hex
        config = self.engine.capture(body.mode)
        self.engine.register(advice, config)
        try:
            identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
            with self.leases.fenced_write(identity, principal.epoch):
                accepted = self.store.submit(principal.owner_id, principal.session_id, body, key, advice, config.public)
        except BaseException:
            self.engine.discard(advice)
            raise
        if accepted.advice_id != advice:
            self.engine.discard(advice)
        self.worker.notify()
        return accepted

    def submit(self, principal, body, key):
        return self._call(self._submit, principal, body, key)

    def detail(self, principal, advice):
        return self._call(self.store.detail, principal.owner_id, advice)

    def list(self, principal, query, task_id, image_id, model_id):
        return self._call(self.store.list, principal.owner_id, query, task_id=task_id, image_id=image_id, model_id=model_id)
