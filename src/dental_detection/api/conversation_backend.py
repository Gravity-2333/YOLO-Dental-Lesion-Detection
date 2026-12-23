"""Authenticated version contexts; message generation is added by P3 chat orchestration."""
import sqlite3

from .dependencies import WritePrincipal
from .errors import ApiError
from ..advice_store import AdviceConflict
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..review_store import ReviewConflict, ReviewNotFound
from ..services.versioned_conversations import ConversationConflict
from ..workspace_maintenance import MaintenanceError, persistence_guard
from ..services.task_worker import WorkerUnavailable


class ConversationBackend:
    def __init__(self, store, leases, *, generations=None, worker=None, engine=None):
        self.store, self.leases = store, leases
        self.generations, self.worker, self.engine = generations, worker, engine
        from ..services.legacy_conversations import LegacyConversations
        self.legacy = LegacyConversations(store.root)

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
        except ConversationConflict as exc:
            raise ApiError(exc.code if exc.code in {"idempotency_conflict", "revision_conflict", "task_busy", "conversation_recycled", "conversation_in_progress"} else "capability_unavailable") from exc
        except AdviceConflict as exc:
            raise ApiError("advice_version_conflict" if exc.code == "advice_version_conflict" else "capability_unavailable") from exc
        except (ReviewConflict, WorkerUnavailable, sqlite3.Error, OSError) as exc:
            raise ApiError("capability_unavailable") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise ApiError("validation_error") from exc

    def _create(self, principal, body, key):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch):
            return self.store.create(principal.owner_id, principal.session_id, body, key)

    def create(self, principal, body, key):
        return self._call(self._create, principal, body, key)

    def _rename(self, principal, conversation, body, key):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch):
            return self.store.rename(principal.owner_id, principal.session_id, conversation, body, key)

    def rename(self, principal, conversation, body, key):
        return self._call(self._rename, principal, conversation, body, key)

    def detail(self, principal, conversation):
        return self._call(self.store.detail, principal.owner_id, conversation)

    def list(self, principal, query, patient_id, keyword="", trashed=False):
        return self._call(self.store.list, principal.owner_id, query, patient_id, keyword, trashed)

    def legacy_list(self, principal, patient_id, query, keyword="", trashed=False):
        return self._call(self.legacy.list, principal.owner_id, patient_id, query, keyword, trashed)

    def _lifecycle(self, principal, source, body, key, patient=None):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        from ..services.conversation_lifecycle import change_conversation, change_legacy
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch):
            if patient is not None:
                return change_legacy(self.legacy, principal.owner_id, principal.session_id, patient, source, body, key)
            return change_conversation(self.store, principal.owner_id, principal.session_id, source, body, key)

    def lifecycle(self, principal, source, body, key, patient=None):
        return self._call(self._lifecycle, principal, source, body, key, patient)

    def legacy_detail(self, principal, patient_id, key):
        return self._call(self.legacy.detail, principal.owner_id, patient_id, key)

    def _legacy_rename(self, principal, patient, source, body, key):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        from ..services.legacy_conversation_rename import rename_legacy
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch):
            return rename_legacy(self.legacy, principal.owner_id, principal.session_id, patient, source, body, key)

    def legacy_rename(self, principal, patient, source, body, key):
        return self._call(self._legacy_rename, principal, patient, source, body, key)

    def _send(self, principal, conversation, body, key, rewrite=False):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        if self.generations is None or self.worker is None or self.engine is None:
            raise ApiError("capability_unavailable")
        self.worker.require_available()
        # Register private configuration before a worker can claim the durable
        # receipt. A retry must never replace a prior admission's frozen config.
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch), \
                persistence_guard(write=True):
            submit = self.generations.rewrite if rewrite else self.generations.submit
            receipt, created, config = submit(principal.owner_id, principal.session_id, conversation, body, key,
                capture=lambda: self.engine.capture("ai"))
            if created:
                self.engine.register(receipt["generation"].generation_id, config)
        self.worker.notify()
        return receipt

    def send(self, principal, conversation, body, key):
        return self._call(self._send, principal, conversation, body, key)

    def _cancel(self, principal, conversation, generation):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        if self.generations is None or self.engine is None:
            raise ApiError("capability_unavailable")
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch), \
                persistence_guard(write=True):
            receipt = self.generations.cancel(principal.owner_id, conversation, generation)
            if receipt["generation"].status == "cancelled":
                self.engine.discard(generation)
            return receipt

    def cancel(self, principal, conversation, generation):
        return self._call(self._cancel, principal, conversation, generation)

    def _branch(self, principal, conversation, body, key):
        if not isinstance(principal, WritePrincipal):
            raise ApiError("lease_conflict")
        from ..services.conversation_branch import branch_conversation
        with self.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id), principal.epoch):
            return branch_conversation(self.store, principal.owner_id, principal.session_id, conversation, body, key)

    def branch(self, principal, conversation, body, key):
        return self._call(self._branch, principal, conversation, body, key)

    def rewrite(self, principal, conversation, body, key):
        return self._call(self._send, principal, conversation, body, key, True)

    def history(self, principal, conversation, revision):
        from ..services.conversation_history import read_history
        return self._call(read_history, self.store, principal.owner_id, conversation, revision)
