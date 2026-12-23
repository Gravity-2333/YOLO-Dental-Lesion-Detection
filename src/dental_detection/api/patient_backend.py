import sqlite3
from ..schemas.patients import Patient
from ..schemas.common import Page
from ..services.patients import PatientQueries
from .errors import ApiError


def patient_response(record) -> Patient:
    return Patient(patient_id=record.id, display_name=record.display_name,
                   external_reference=record.external_reference, notes=record.notes,
                   created_at=record.created_at, updated_at=record.updated_at,
                   archived=record.is_archived)


class PatientBackend:
    def __init__(self, storage_dir, leases=None):
        self.queries = PatientQueries(storage_dir)
        from ..services.patient_commands import PatientCommands
        self.writer = PatientCommands(storage_dir, leases) if leases is not None else None

    def _call(self, function, *args, **kwargs):
        from ..workspace_store import RecordNotFoundError, WorkspaceError
        try:
            return function(*args, **kwargs)
        except RecordNotFoundError as exc:
            raise ApiError("resource_not_found") from exc
        except (sqlite3.Error, WorkspaceError) as exc:
            raise ApiError("capability_unavailable") from exc

    def list(self, principal, query, include_archived, keyword=""):
        rows, total = self._call(self.queries.list, principal.owner_id,
                                 include_archived=include_archived,
                                 page=query.page, page_size=query.page_size, keyword=keyword)
        return Page[Patient](items=[patient_response(row) for row in rows], total=total,
                             page=query.page, page_size=query.page_size)

    def detail(self, principal, patient_id):
        return patient_response(self._call(self.queries.detail, principal.owner_id, patient_id))

    def write(self, principal, action, body, key, patient_id=None):
        if self.writer is None:
            raise ApiError("capability_unavailable")
        from .task_backend import TaskBackend
        from .dependencies import WritePrincipal
        from ..edit_lease import LeaseIdentity
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
        return TaskBackend._call(self.writer.execute, identity, principal.epoch, action, body, key, patient_id)
