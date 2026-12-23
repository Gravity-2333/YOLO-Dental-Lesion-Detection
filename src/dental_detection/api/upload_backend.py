"""Sequential ingestion under the authenticated client's full lease fence."""
from .dependencies import WritePrincipal
from .errors import ApiError
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..upload_store import UploadTooLarge
from ..schemas.upload import UploadReady, UploadOutcome, UploadBatch
from ..workspace_maintenance import MaintenanceError


class UploadBackend:
    def __init__(self, uploads, leases):
        self.uploads = uploads
        self.leases = leases

    def create(self, principal, files):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
        outcomes, consumed = [], 0
        try:
            with self.leases.fenced_write(identity, principal.epoch):
                for index, file in enumerate(files):
                    try:
                        record, read = self.uploads.create(principal.owner_id, file.file, file.filename, batch_bytes=consumed)
                        consumed += read
                        fields = UploadReady.model_fields
                        outcomes.append(UploadOutcome(index=index, upload=UploadReady(**{key: record[key] for key in fields})))
                    except MaintenanceError:
                        raise
                    except ValueError as exc:
                        consumed += getattr(exc, "bytes_read", 0)
                        outcomes.append(UploadOutcome(index=index, error_code="upload_too_large" if isinstance(exc, UploadTooLarge) else "validation_error"))
                    except OSError as exc:
                        # A storage PermissionError is not an expired login.
                        raise ApiError("internal_error") from exc
                return UploadBatch(items=outcomes)
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except OSError as exc:
            raise ApiError("internal_error") from exc
