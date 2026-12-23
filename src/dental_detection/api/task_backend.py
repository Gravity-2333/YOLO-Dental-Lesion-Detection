"""Thin task API adapter; runtime must explicitly supply a real worker pipeline."""
import sqlite3
from pydantic import ValidationError

from .dependencies import WritePrincipal
from .errors import ApiError
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..task_store import TaskConflict, TaskNotFound
from ..workspace_maintenance import MaintenanceError
from ..services.task_worker import WorkerUnavailable
from ..services.task_preparation import CudaUnavailable, DetectionSourceUnavailable, ModelUnavailable, UploadReadUnavailable
from ..services.task_redetection import submit_redetection
from ..upload_store import UploadNotFound, UploadTooLarge
from ..services.asset_queries import AssetUnavailable
from ..review_store import ReviewNotFound


class TaskBackend:
    def __init__(self, store, writer):
        if writer.store is not store:
            raise ValueError("Task adapter and writer must share the same store")
        self.store = store
        self.writer = writer

    @staticmethod
    def _call(operation, *args):
        try:
            return operation(*args)
        except DetectionSourceUnavailable as exc:
            code = "capability_unavailable" if exc.read_failure else "resource_not_found"
            raise ApiError(code, details={"unavailable_ordinals": ",".join(map(str, exc.ordinals))}) from exc
        except (TaskNotFound, UploadNotFound, ReviewNotFound) as exc:
            raise ApiError("resource_not_found") from exc
        except UploadTooLarge as exc:
            raise ApiError("upload_too_large") from exc
        except CudaUnavailable as exc:
            raise ApiError("cuda_unavailable") from exc
        except ModelUnavailable as exc:
            raise ApiError("model_unavailable") from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except TaskConflict as exc:
            code = {"task_busy": "task_busy", "idempotency_conflict": "idempotency_conflict",
                    "patient_archived": "patient_archived", "task_schema_required": "capability_unavailable"}.get(exc.code, "task_state_conflict")
            if exc.code == "revision_conflict":
                code = "revision_conflict"
            if exc.code == "draft_pending":
                code = "draft_pending"
            raise ApiError(code) from exc
        except (sqlite3.Error, WorkerUnavailable, AssetUnavailable, UploadReadUnavailable) as exc:
            raise ApiError("capability_unavailable") from exc
        except (ValidationError, ValueError) as exc:
            raise ApiError("validation_error") from exc

    @staticmethod
    def _identity(principal):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        return LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)

    def submit(self, principal, body, key):
        return self._call(self.writer.submit, self._identity(principal), principal.epoch, body, key)

    def redetect(self, principal, source, body, key):
        return self._call(submit_redetection, self.writer, self._identity(principal), principal.epoch, source, body, key)

    def cancel(self, principal, task_id):
        return self._call(self.writer.cancel, self._identity(principal), principal.epoch, task_id)

    def detail(self, principal, task_id):
        return self._call(self.store.detail, principal.owner_id, task_id)

    def list(self, principal, query, patient_id, trashed=False):
        return self._call(self.store.list, principal.owner_id, query, patient_id, trashed)
