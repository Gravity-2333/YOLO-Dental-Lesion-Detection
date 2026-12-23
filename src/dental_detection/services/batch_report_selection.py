"""Bind selected results on the caller's admission transaction.

No file writes, task creation, latest-version substitution or draft reads occur
here. Terminal task outcomes are captured with the selected versions;
durable admission remains the caller's duty.
"""
from dataclasses import dataclass
import json

from ..advice_store import AdviceStore
from ..review_store import ReviewConflict, ReviewNotFound, canonical, digest
from ..schemas.batch_reports import BatchReportRequest
from ..task_store import TERMINAL, current_task_items
from .result_versions import ResultVersions


@dataclass(frozen=True)
class BoundBatchSelection:
    payload_json: str

    @property
    def payload(self):
        # Callers cannot mutate the authoritative copy kept by this binding.
        return json.loads(self.payload_json)

    @property
    def sha256(self):
        return digest(self.payload)


def bind_batch_selection(connection, owner, request):
    """Return complete immutable selections, or fail without partial admission.

    The caller must already hold the lease fence and database transaction that
    will publish the job. Refuse autocommit connections so cross-item reads
    cannot accidentally observe different commits.
    """
    if not connection.in_transaction:
        raise ValueError("Batch binding requires an admission transaction")
    request = BatchReportRequest.model_validate(
        request.model_dump(mode="json") if isinstance(request, BatchReportRequest) else request
    )
    task = connection.execute(
        "SELECT patient_id,status FROM detection_tasks WHERE id=? AND owner_user_id=?",
        (request.task_id, owner),
    ).fetchone()
    if task is None:
        raise ReviewNotFound("Batch task not found")
    if task["status"] not in TERMINAL:
        from ..report_store import ReportConflict
        raise ReportConflict("batch_detection_in_progress")
    patient = task["patient_id"]
    outcomes = []
    for item in current_task_items(connection, owner, patient, request.task_id):
        if item.status not in TERMINAL:
            raise ReviewConflict("Batch task outcome mismatch")
        outcomes.append(item.model_dump(mode="json"))
    if not 1 <= len(outcomes) <= 50:
        raise ReviewConflict("Batch task items missing or exceed limit")
    published = {
        (item["image_id"], result["model_id"], result["raw_version"])
        for item in outcomes for result in item["result_refs"]["models"]
    }
    snapshots = []
    references = []
    for ordinal, selection in enumerate(request.selections):
        snapshot = ResultVersions.bind(
            connection, owner, task_id=request.task_id, image_id=selection.image_id,
            model_id=selection.model_id, target=selection.target,
        ).payload
        if snapshot["patient_id"] != patient:
            raise ReviewConflict("Batch result patient mismatch")
        if (selection.image_id, selection.model_id, snapshot["raw_version"]) not in published:
            raise ReviewConflict("Batch selection is not a published task result")
        if selection.advice_id is not None:
            snapshot["advice"] = AdviceStore.report_payload(
                connection, owner, selection.advice_id, snapshot,
            )
        snapshots.append(snapshot)
        references.append(dict(
            ordinal=ordinal, image_id=selection.image_id, model_id=selection.model_id,
            raw_version=snapshot["raw_version"],
            revision_id=snapshot["target"].get("revision_id"),
            advice_id=selection.advice_id,
        ))
    return BoundBatchSelection(canonical(dict(
        owner_id=owner, patient_id=patient, task_id=request.task_id,
        format=request.format, task_status=task["status"], outcomes=outcomes,
        snapshots=snapshots, references=references,
    )))
