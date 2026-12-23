"""Transactional batch admission primitives; the host owns lease fencing."""
from datetime import datetime, timedelta
import json
from uuid import uuid4

from ..report_store import ReportConflict
from ..review_store import ReviewConflict, canonical, digest, now
from ..schemas.batch_reports import BatchReportRequest
from ..schemas.detection import TaskItemState
from ..schemas.reports import ReportAccepted
from ..task_store import TERMINAL
from .batch_report_selection import bind_batch_selection


def admit_batch_report(connection, owner, session, request, key):
    """Publish all references and the idempotency receipt in one transaction.

    The caller must hold a BEGIN IMMEDIATE write transaction and a current
    edit-lease fence; it must roll back on any exception. This is not an HTTP
    entry point and does not start a worker or render files.
    """
    if not connection.in_transaction:
        raise ValueError("Batch admission requires a write transaction")
    if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=13").fetchone():
        raise ReportConflict("report_schema_required")
    request = BatchReportRequest.model_validate(
        request.model_dump(mode="json") if isinstance(request, BatchReportRequest) else request
    )
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ValueError("Invalid idempotency key")
    request_hash = digest(request.model_dump(mode="json", exclude_none=True))
    previous = connection.execute("""SELECT request_sha256,response_json FROM idempotency_records
        WHERE owner_user_id=? AND session_id=? AND action='batch_report' AND idempotency_key=?""",
        (owner, session, key)).fetchone()
    if previous:
        if previous["request_sha256"] != request_hash:
            raise ReportConflict("idempotency_conflict")
        return ReportAccepted.model_validate_json(previous["response_json"])
    if (connection.execute("SELECT 1 FROM report_jobs WHERE active_slot=1").fetchone()
            or connection.execute("SELECT 1 FROM batch_report_jobs WHERE active_slot=1").fetchone()):
        raise ReportConflict("task_busy")
    bound = bind_batch_selection(connection, owner, request)
    payload = bound.payload
    report, stamp = uuid4().hex, now()
    connection.execute("""INSERT INTO batch_report_jobs
        (id,owner_user_id,patient_id,task_id,report_format,status,snapshot_json,
         snapshot_sha256,active_slot,created_at)
        VALUES (?,?,?,?,?,'queued',?,?,1,?)""",
        (report, owner, payload["patient_id"], request.task_id, request.format,
         bound.payload_json, bound.sha256, stamp))
    for reference, snapshot in zip(payload["references"], payload["snapshots"], strict=True):
        connection.execute("""INSERT INTO batch_report_results
            (report_id,ordinal,owner_user_id,patient_id,task_id,image_id,model_id,
             source,raw_version,revision_id,advice_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (report, reference["ordinal"], owner, payload["patient_id"], request.task_id,
             reference["image_id"], reference["model_id"], snapshot["target"]["source"],
             reference["raw_version"], reference["revision_id"], reference["advice_id"]))
    accepted = ReportAccepted(report_id=report, status="queued")
    expires = (datetime.fromisoformat(stamp) + timedelta(hours=24)).isoformat()
    connection.execute("INSERT INTO idempotency_records VALUES (?,?,'batch_report',?,?,?,?,?)",
        (owner, session, key, request_hash, accepted.model_dump_json(), stamp, expires))
    return accepted


def load_batch_snapshot(connection, row):
    """Check persisted snapshot identity and every normalized result reference."""
    payload = json.loads(row["snapshot_json"])
    if digest(payload) != row["snapshot_sha256"]:
        raise ReviewConflict("Batch report digest mismatch")
    for field, column in (("owner_id", "owner_user_id"), ("patient_id", "patient_id"),
                          ("task_id", "task_id"), ("format", "report_format")):
        if payload[field] != row[column]:
            raise ReviewConflict("Batch report scope mismatch")
    if payload["task_status"] not in TERMINAL or not 1 <= len(payload["outcomes"]) <= 50:
        raise ReviewConflict("Invalid batch outcomes")
    outcomes = [TaskItemState.model_validate(value) for value in payload["outcomes"]]
    if (len({item.ordinal for item in outcomes}) != len(outcomes)
            or any(item.status not in TERMINAL for item in outcomes)):
        raise ReviewConflict("Invalid batch outcome identity or status")
    published = {(item.image_id, result.model_id, result.raw_version)
                 for item in outcomes for result in item.result_refs.models}
    selected = []
    references = []
    for ordinal, item in enumerate(payload["snapshots"]):
        if any(item[field] != payload[field] for field in ("owner_id", "patient_id", "task_id")):
            raise ReviewConflict("Batch result scope mismatch")
        if (item["image_id"], item["model_id"], item["raw_version"]) not in published:
            raise ReviewConflict("Batch snapshot result was not published")
        if item["target"].get("source") == "raw" and item["target"].get("raw_version") != item["raw_version"]:
            raise ReviewConflict("Batch raw version mismatch")
        advice_id = item.get("advice", {}).get("advice_id")
        selected.append(dict(image_id=item["image_id"], model_id=item["model_id"],
                             target=item["target"], advice_id=advice_id))
        references.append(dict(ordinal=ordinal, image_id=item["image_id"], model_id=item["model_id"],
                               raw_version=item["raw_version"], revision_id=item["target"].get("revision_id"),
                               advice_id=advice_id))
    BatchReportRequest(task_id=payload["task_id"], format=payload["format"], selections=selected)
    if references != payload["references"]:
        raise ReviewConflict("Batch snapshot reference mismatch")
    rows = connection.execute("SELECT * FROM batch_report_results WHERE report_id=? ORDER BY ordinal",
                              (row["id"],)).fetchall()
    if len(rows) != len(references):
        raise ReviewConflict("Batch stored reference count mismatch")
    for stored, reference, item in zip(rows, references, payload["snapshots"], strict=True):
        if (any(stored[key] != value for key, value in reference.items())
                or stored["source"] != item["target"]["source"]
                or any(stored[column] != payload[field] for field, column in
                       (("owner_id", "owner_user_id"), ("patient_id", "patient_id"), ("task_id", "task_id")))):
            raise ReviewConflict("Batch stored reference mismatch")
    return json.loads(canonical(payload))
