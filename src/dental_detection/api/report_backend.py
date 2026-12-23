"""Versioned report admission and authenticated reads; no rendering on requests."""
import sqlite3
from pydantic import ValidationError

from .dependencies import WritePrincipal
from .errors import ApiError
from .asset_backend import VerifiedAssetResponse
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..report_store import ReportConflict
from ..report_lifecycle import ReportLifecycle
from ..review_store import ReviewNotFound, ReviewConflict
from ..services.asset_queries import AssetUnavailable
from ..services.report_files import ReportFiles
from ..services.task_worker import WorkerUnavailable
from ..workspace_maintenance import MaintenanceError
from ..advice_store import AdviceConflict


class ReportBackend:
    def __init__(self, store, worker, leases):
        if worker.store is not store:
            raise ValueError("Report adapter and worker must share the same store")
        self.store, self.worker, self.leases = store, worker, leases
        self.files = ReportFiles(store)
        self.lifecycle = ReportLifecycle(store.root, leases)

    @staticmethod
    def _call(operation, *args):
        try:
            return operation(*args)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except ReportConflict as exc:
            raise ApiError(exc.code if exc.code in {"task_busy", "idempotency_conflict", "report_state_conflict", "report_in_progress", "report_recycle_conflict", "batch_detection_in_progress"} else "capability_unavailable") from exc
        except AdviceConflict as exc:
            raise ApiError("advice_version_conflict" if exc.code == "advice_version_conflict" else "capability_unavailable") from exc
        except (ReviewConflict, AssetUnavailable, WorkerUnavailable, sqlite3.Error) as exc:
            raise ApiError("capability_unavailable") from exc
        except (ValidationError, ValueError) as exc:
            raise ApiError("validation_error") from exc

    def _submit(self, principal, body, key, batch=False):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        self.worker.require_available()
        identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
        with self.leases.fenced_write(identity, principal.epoch):
            operation = self.store.submit_batch if batch else self.store.submit
            accepted = operation(principal.owner_id, principal.session_id, body, key)
        self.worker.notify()
        return accepted

    def submit(self, principal, body, key):
        return self._call(self._submit, principal, body, key)

    def submit_batch(self, principal, body, key):
        return self._call(self._submit, principal, body, key, True)

    def detail(self, principal, report):
        return self._call(self.store.detail, principal.owner_id, report)

    def list(self, principal, query, trashed=False):
        return self._call(self.store.list, principal.owner_id, query, trashed)

    def download(self, principal, report):
        return VerifiedAssetResponse(self._call(self.files.open, principal.owner_id, report), attachment=True)

    def recycle_state(self, principal, report):
        return self._call(self.lifecycle.state, principal.owner_id, report)

    def recycle_change(self, principal, report, body):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
        return self._call(lambda: self.lifecycle.change(identity, principal.epoch, report,
                          expected_revision=body.expected_revision, trashed=body.trashed))
