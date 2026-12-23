"""History visibility only; never delete task results, images, cases or reports."""
import re
from datetime import datetime, timedelta

from .edit_lease import LeaseIdentity
from .review_store import ReviewStore, ReviewNotFound, digest, now
from .services.legacy_history_queries import LegacyHistoryQueries
from .task_store import TERMINAL
from .schemas.history import HistoryBatchRequest, HistoryBatchResult


class HistoryConflict(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class HistoryLifecycle:
    def __init__(self, root, leases):
        self.store = ReviewStore(root)
        self.legacy = LegacyHistoryQueries(root)
        self.leases = leases

    def _context(self, connection, owner, kind, resource, legacy_refs=None):
        if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=12").fetchone():
            raise HistoryConflict("history_recycle_schema_required")
        if kind == "task":
            row = connection.execute("""SELECT t.status,t.patient_id FROM detection_tasks t
                WHERE t.id=? AND t.owner_user_id=?""",
                (resource, owner)).fetchone()
            if row is None:
                raise ReviewNotFound("History task not found")
            patient = row["patient_id"]
            column = "task_id"
            terminal = row["status"] in TERMINAL
        elif kind == "legacy":
            if not isinstance(resource, str) or not re.fullmatch(r"[0-9a-f]{64}", resource):
                raise ValueError("Invalid legacy history identity")
            # Read by immutable original file position/content key, never by a duplicate legacy ID.
            references = legacy_refs if legacy_refs is not None else self.legacy.references(owner)
            if resource not in references:
                raise ReviewNotFound("Legacy history changed or not found")
            patient = references[resource]
            column, terminal = "legacy_key", True
        else:
            raise ValueError("Invalid history kind")
        previous = connection.execute(f"SELECT * FROM history_lifecycle WHERE {column}=? AND owner_user_id=?",
                                      (resource, owner)).fetchone()
        return column, terminal, previous, patient

    @staticmethod
    def _result(kind, resource, previous):
        return dict(kind=kind, resource_id=resource, state=previous["state"] if previous else "active",
                    revision=previous["revision"] if previous else 0,
                    updated_at=previous["updated_at"] if previous else None)

    def state(self, owner, kind, resource):
        with self.store.connection() as connection:
            _, _, previous, _ = self._context(connection, owner, kind, resource)
            return self._result(kind, resource, previous)

    def change(self, identity, epoch, kind, resource, *, expected_revision, trashed):
        if not isinstance(identity, LeaseIdentity):
            raise PermissionError("Authenticated lease required")
        if type(expected_revision) is not int or expected_revision < 0 or type(trashed) is not bool:
            raise ValueError("Invalid history recycle command")
        with self.leases.fenced_write(identity, epoch), self.store.connection(True) as connection:
            column, terminal, previous, _ = self._context(connection, identity.owner_id, kind, resource)
            version = previous["revision"] if previous else 0
            if version != expected_revision:
                raise HistoryConflict("history_recycle_conflict")
            if not terminal:
                raise HistoryConflict("history_in_progress")
            state = "trashed" if trashed else "active"
            if state == (previous["state"] if previous else "active"):
                return self._result(kind, resource, previous)
            return self._apply(connection, identity.owner_id, kind, resource, column, version, state)

    @staticmethod
    def _apply(connection, owner, kind, resource, column, version, state):
        stamp = now()
        entry = digest(dict(owner=owner, kind=kind, resource=resource))
        connection.execute("""INSERT INTO history_lifecycle
            (entry_id,owner_user_id,task_id,legacy_key,state,revision,updated_at)
            VALUES (?,?,?,?,?,?,?) ON CONFLICT(entry_id) DO UPDATE SET
            state=excluded.state,revision=excluded.revision,updated_at=excluded.updated_at""",
            (entry, owner, resource if column == "task_id" else None,
             resource if column == "legacy_key" else None, state, version + 1, stamp))
        return dict(kind=kind, resource_id=resource, state=state, revision=version + 1, updated_at=stamp)

    def preview(self, owner, kind, patient, trashed):
        if kind not in ("task", "legacy") or not isinstance(patient, str) or not 1 <= len(patient) <= 200:
            raise ValueError("Select a patient before batch history operations")
        with self.store.connection() as connection:
            if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=12").fetchone():
                raise HistoryConflict("history_recycle_schema_required")
            refs = self.legacy.references(owner) if kind == "legacy" else None
            if kind == "task":
                resources = [row[0] for row in connection.execute("""SELECT t.id FROM detection_tasks t
                    WHERE t.owner_user_id=? AND t.patient_id=?
                    ORDER BY t.created_at DESC,t.id""", (owner, patient))]
            else:
                resources = [key for key, reference in refs.items() if reference == patient]
            entries, skipped = [], 0
            for resource in resources:
                _, terminal, previous, _ = self._context(connection, owner, kind, resource, refs)
                if (previous["state"] if previous else "active") == ("trashed" if trashed else "active"):
                    continue
                if not terminal:
                    skipped += 1
                    continue
                entries.append(dict(resource_id=resource, expected_revision=previous["revision"] if previous else 0))
            return dict(kind=kind, patient_reference=patient, trashed=trashed, entries=entries, skipped_running=skipped)

    def change_batch(self, identity, epoch, request, key):
        if not isinstance(identity, LeaseIdentity):
            raise PermissionError("Authenticated lease required")
        body = HistoryBatchRequest.model_validate(request.model_dump(mode="json"))
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        ids = [entry.resource_id for entry in body.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate history selection")
        checksum = digest(body.model_dump(mode="json"))
        with self.leases.fenced_write(identity, epoch), self.store.connection(True) as connection:
            old = connection.execute("""SELECT request_sha256,response_json FROM idempotency_records
                WHERE owner_user_id=? AND session_id=? AND action='history_batch' AND idempotency_key=?""",
                (identity.owner_id, identity.session_id, key)).fetchone()
            if old:
                if old[0] != checksum:
                    raise HistoryConflict("idempotency_conflict")
                return HistoryBatchResult.model_validate_json(old[1])
            refs = self.legacy.references(identity.owner_id) if body.kind == "legacy" else None
            state = "trashed" if body.trashed else "active"
            for entry in body.entries:
                column, terminal, previous, patient = self._context(connection, identity.owner_id, body.kind, entry.resource_id, refs)
                version = previous["revision"] if previous else 0
                if patient != body.patient_reference:
                    raise ReviewNotFound("History patient does not match confirmed selection")
                if not terminal:
                    raise HistoryConflict("history_in_progress")
                if version != entry.expected_revision or (previous["state"] if previous else "active") == state:
                    raise HistoryConflict("history_recycle_conflict")
                self._apply(connection, identity.owner_id, body.kind, entry.resource_id, column, version, state)
            result = HistoryBatchResult(kind=body.kind, patient_reference=body.patient_reference,
                trashed=body.trashed, count=len(body.entries), request_sha256=checksum)
            stamp = now()
            expires = (datetime.fromisoformat(stamp) + timedelta(hours=24)).isoformat()
            connection.execute("INSERT INTO idempotency_records VALUES (?,?,'history_batch',?,?,?,?,?)",
                (identity.owner_id, identity.session_id, key, checksum, result.model_dump_json(), stamp, expires))
            return result
