import sqlite3
from pydantic import ValidationError
from .dependencies import WritePrincipal
from .errors import ApiError
from ..detection_preferences import DetectionPreferencesStore, PreferencesConflict
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..review_store import ReviewConflict, ReviewNotFound
from ..workspace_maintenance import MaintenanceError


class SettingsBackend:
    def __init__(self, root, leases, *, viewing_defaults=None, advice_defaults=None, chat_defaults=None, registry=None, default_name=None):
        self.store = DetectionPreferencesStore(root, viewing_defaults=viewing_defaults, advice_defaults=advice_defaults, chat_defaults=chat_defaults,
            registry=registry, default_name=default_name)
        self.leases = leases

    @staticmethod
    def _call(operation):
        try:
            return operation()
        except PreferencesConflict as exc:
            raise ApiError(exc.code) from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except MaintenanceError as exc:
            raise ApiError("maintenance_conflict") from exc
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (ReviewConflict, ValueError, ValidationError, OSError, sqlite3.Error) as exc:
            raise ApiError("capability_unavailable") from exc

    def detail(self, principal):
        def read():
            try:
                return self.store.read(principal.owner_id)
            except OSError as exc:
                # File permissions are not session authentication failures.
                raise ApiError("internal_error") from exc
        return self._call(read)

    def update(self, principal, body, key):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        def write():
            identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
            with self.leases.fenced_write(identity, principal.epoch):
                try:
                    return self.store.update(principal.owner_id, principal.session_id, body, key)
                except OSError as exc:
                    raise ApiError("internal_error") from exc
        return self._call(write)
