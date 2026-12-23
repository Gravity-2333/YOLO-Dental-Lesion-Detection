import sqlite3
from pydantic import ValidationError
from ..services.case_queries import CaseQueries
from ..review_store import ReviewNotFound, ReviewConflict
from .errors import ApiError
from ..case_lifecycle import CaseLifecycle, CaseRecycled, CaseRecycleUnavailable
from ..edit_lease import LeaseConflict
from ..workspace_maintenance import MaintenanceError


class CaseBackend:
    def __init__(self, storage_dir, leases=None):
        from ..services.legacy_history_queries import LegacyHistoryQueries
        self.history = LegacyHistoryQueries(storage_dir)
        from ..history_lifecycle import HistoryLifecycle
        self.history_lifecycle = HistoryLifecycle(storage_dir, leases)
        self.queries = CaseQueries(storage_dir)
        self.lifecycle = CaseLifecycle(storage_dir, leases)
        from ..services.case_commands import CaseCommands
        self.writer = CaseCommands(storage_dir, leases) if leases is not None else None

    def _call(self, method, principal, *args):
        try:
            return getattr(self.queries, method)(principal.owner_id, *args)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (sqlite3.Error, ReviewConflict, ValidationError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ApiError("capability_unavailable") from exc

    def detail(self, principal, case_id):
        return self._call("detail", principal, case_id)

    def list(self, principal, query, patient_id, keyword="", trashed=False, filters=None):
        return self._call("list", principal, query, patient_id, keyword, trashed, filters)

    def legacy_history(self, principal, query, key=None, patient_reference="", trashed=False):
        try:
            reader = self.history
            return reader.list(principal.owner_id, query, patient_reference, trashed) if key is None else reader.detail(principal.owner_id, key)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (OSError, ValueError, TypeError, sqlite3.Error, ReviewConflict) as exc:
            raise ApiError("capability_unavailable") from exc

    def save(self, principal, body, key):
        if self.writer is None:
            raise ApiError("capability_unavailable")
        from .task_backend import TaskBackend
        identity = TaskBackend._identity(principal)
        def operation():
            try:
                return self.writer.save(identity, principal.epoch, body, key)
            except ReviewNotFound as exc:
                raise ApiError("resource_not_found") from exc
            except CaseRecycled as exc:
                raise ApiError("case_recycled") from exc
            except ReviewConflict as exc:
                raise ApiError("capability_unavailable") from exc
        return TaskBackend._call(operation)


    def recycle_state(self, principal, case_id):
        try:
            return self.lifecycle.state(principal.owner_id, case_id)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (ReviewConflict, sqlite3.Error) as exc:
            raise ApiError("capability_unavailable") from exc

    def recycle_change(self, principal, case_id, body):
        from .task_backend import TaskBackend
        identity = TaskBackend._identity(principal)
        if self.writer is None:
            raise ApiError("capability_unavailable")
        try:
            return self.lifecycle.change(identity, principal.epoch, case_id,
                expected_revision=body.expected_revision, trashed=body.trashed)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except CaseRecycleUnavailable as exc:
            raise ApiError("capability_unavailable") from exc
        except ReviewConflict as exc:
            raise ApiError("revision_conflict") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except sqlite3.Error as exc:
            raise ApiError("capability_unavailable") from exc

    @staticmethod
    def _history_call(operation):
        from ..history_lifecycle import HistoryConflict
        try:
            return operation()
        except HistoryConflict as exc:
            raise ApiError(exc.code if exc.code in {"history_in_progress", "history_recycle_conflict", "idempotency_conflict"}
                           else "capability_unavailable") from exc
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except (OSError, ValueError, sqlite3.Error, ReviewConflict) as exc:
            raise ApiError("capability_unavailable") from exc

    def history_recycle(self, principal, kind, resource_id, body=None):
        from .task_backend import TaskBackend
        def operation():
            if body is None:
                return self.history_lifecycle.state(principal.owner_id, kind, resource_id)
            identity = TaskBackend._identity(principal)
            if self.history_lifecycle.leases is None:
                raise ApiError("capability_unavailable")
            return self.history_lifecycle.change(identity, principal.epoch, kind, resource_id,
                expected_revision=body.expected_revision, trashed=body.trashed)
        return self._history_call(operation)

    def history_batch_preview(self, principal, kind, patient, trashed):
        return self._history_call(lambda: self.history_lifecycle.preview(principal.owner_id, kind, patient, trashed))

    def history_batch(self, principal, body, key):
        from .task_backend import TaskBackend
        def operation():
            identity = TaskBackend._identity(principal)
            if self.history_lifecycle.leases is None:
                raise ApiError("capability_unavailable")
            return self.history_lifecycle.change_batch(identity, principal.epoch, body, key)
        return self._history_call(operation)
