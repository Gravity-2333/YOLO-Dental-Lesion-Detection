"""Authenticated patient commands on existing v6+ storage; no legacy initializer."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from ..edit_lease import LeaseIdentity
from ..review_store import canonical, digest, now
from ..schemas.patients import Patient, PatientWriteRequest, PatientUpdateRequest, PatientArchiveRequest
from ..task_store import TaskStore, TaskConflict, TaskNotFound


def response(row):
    return Patient(patient_id=row["id"], display_name=row["display_name"],
        external_reference=row["external_reference"], notes=row["notes"],
        created_at=row["created_at"], updated_at=row["updated_at"], archived=bool(row["is_archived"]))


class PatientCommands:
    def __init__(self, root, leases):
        self.store = TaskStore(root)
        self.leases = leases

    def execute(self, identity, epoch, action, body, key, patient_id=None):
        if not isinstance(identity, LeaseIdentity):
            raise PermissionError("Authenticated patient identity required")
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        contract = {"create": PatientWriteRequest, "update": PatientUpdateRequest, "archive": PatientArchiveRequest}[action]
        body = contract.model_validate(body.model_dump(mode="json"))
        payload = {"patient_id": patient_id, "body": body.model_dump(mode="json")}
        payload_hash = digest(payload)
        scope = "patient:" + action
        with self.leases.fenced_write(identity, epoch):
            with self.store.connection(write=True) as connection:
                owner = connection.execute("SELECT role,is_active FROM users WHERE id=?", (identity.owner_id,)).fetchone()
                if owner is None or owner["role"] != "owner" or not owner["is_active"]:
                    raise PermissionError("Active workspace owner required")
                prior = connection.execute("""SELECT request_sha256,response_json,expires_at FROM idempotency_records
                    WHERE owner_user_id=? AND session_id=? AND action=? AND idempotency_key=?""",
                    (identity.owner_id, identity.session_id, scope, key)).fetchone()
                if prior is not None:
                    if datetime.fromisoformat(prior["expires_at"]) > datetime.now(timezone.utc):
                        if prior["request_sha256"] != payload_hash:
                            raise TaskConflict("idempotency_conflict")
                        return Patient.model_validate_json(prior["response_json"])
                    connection.execute("DELETE FROM idempotency_records WHERE owner_user_id=? AND session_id=? AND action=? AND idempotency_key=?",
                        (identity.owner_id, identity.session_id, scope, key))
                stamp = now()
                if action == "create":
                    patient_id = uuid4().hex
                    connection.execute("""INSERT INTO patients
                        (id,owner_user_id,display_name,external_reference,notes,created_at,updated_at,is_archived)
                        VALUES (?,?,?,?,?,?,?,0)""", (patient_id, identity.owner_id, body.display_name,
                            body.external_reference, body.notes, stamp, stamp))
                else:
                    row = connection.execute("SELECT * FROM patients WHERE id=? AND owner_user_id=?", (patient_id, identity.owner_id)).fetchone()
                    if row is None:
                        raise TaskNotFound("Patient not found")
                    if datetime.fromisoformat(row["updated_at"]) != body.expected_updated_at:
                        raise TaskConflict("revision_conflict")
                    # Guarantee a changed version even if the wall clock moves backwards.
                    previous = datetime.fromisoformat(row["updated_at"])
                    stamp = max(datetime.now(timezone.utc), previous + timedelta(microseconds=1)).isoformat()
                    if action == "update":
                        connection.execute("UPDATE patients SET display_name=?,external_reference=?,notes=?,updated_at=? WHERE id=? AND owner_user_id=?",
                            (body.display_name, body.external_reference, body.notes, stamp, patient_id, identity.owner_id))
                    else:
                        if body.archived and connection.execute("""SELECT 1 FROM detection_tasks
                            WHERE patient_id=? AND owner_user_id=? AND status IN ('queued','running') LIMIT 1""", (patient_id, identity.owner_id)).fetchone():
                            raise TaskConflict("task_busy")
                        connection.execute("UPDATE patients SET is_archived=?,updated_at=? WHERE id=? AND owner_user_id=?",
                            (int(body.archived), stamp, patient_id, identity.owner_id))
                result = response(connection.execute("SELECT * FROM patients WHERE id=? AND owner_user_id=?", (patient_id, identity.owner_id)).fetchone())
                expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
                connection.execute("INSERT INTO idempotency_records VALUES (?,?,?,?,?,?,?,?)",
                    (identity.owner_id, identity.session_id, scope, key, payload_hash, canonical(result.model_dump(mode="json")), now(), expires))
                return result
