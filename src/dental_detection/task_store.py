"""Durable batch state. Client lease guards admission, never accepted execution."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .review_store import ReviewConflict, canonical, digest, now
from .schemas.detection import DetectionRequest, TaskAccepted, TaskDetail, TaskItemState, TaskParameters, TaskResultRefs, ItemCompletion, RedetectionSource
from .schemas.common import Page, PageQuery
from .workspace_maintenance import persistence_guard

TERMINAL = frozenset({"succeeded", "partial", "failed", "cancelled", "interrupted"})


class TaskConflict(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class TaskNotFound(ValueError):
    pass


def current_task_items(connection, owner, patient, task):
    """Read detection outcomes and their published case revisions in one transaction."""
    revisions = {
        (row["image_id"], row["model_id"], row["raw_version"]): row
        for row in connection.execute("""
            SELECT s.image_id, r.model_id, r.raw_version, s.case_id, c.revision_id
            FROM saved_cases s JOIN case_results c ON c.case_id=s.case_id
            JOIN raw_results r ON r.raw_version=c.raw_version AND r.owner_user_id=s.owner_user_id
                AND r.patient_id=s.patient_id AND r.task_id=s.task_id AND r.image_id=s.image_id
            WHERE s.owner_user_id=? AND s.patient_id=? AND s.task_id=?""", (owner, patient, task))
    }
    items = []
    for row in connection.execute("SELECT * FROM task_items WHERE task_id=? AND owner_user_id=? ORDER BY ordinal", (task, owner)):
        if row["patient_id"] != patient:
            raise ReviewConflict("Task item patient mismatch")
        refs = TaskResultRefs.model_validate_json(row["result_refs_json"])
        published = 0
        for model in refs.models:
            current = revisions.get((row["image_id"], model.model_id, model.raw_version))
            if current is not None:
                refs.case_id = current["case_id"]
                model.revision_id = current["revision_id"]
                published += 1
        persistence = "saved" if published and published == len(refs.models) else row["persistence_status"]
        items.append(TaskItemState(
            ordinal=row["ordinal"], upload_id=row["upload_id"], image_id=row["image_id"],
            status=row["status"], persistence_status=persistence, error_code=row["error_code"], result_refs=refs,
        ))
    return items


@dataclass(frozen=True)
class Execution:
    task_id: str
    owner_id: str
    snapshot_sha256: str
    snapshot_json: str

    @property
    def snapshot(self):
        return json.loads(self.snapshot_json)


class TaskStore:
    def __init__(self, root):
        self.database = Path(root).resolve() / "workspace/workspace.sqlite3"

    @contextmanager
    def connection(self, *, write=False):
        with persistence_guard(write=write):
            connection = sqlite3.connect(self.database.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True, timeout=10)
            connection.row_factory = sqlite3.Row
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
                if versions not in (list(range(1, 7)), list(range(1, 8)), list(range(1, 9)), list(range(1, 10)), list(range(1, 11)), list(range(1, 12)), list(range(1, 13)), list(range(1, 14))):
                    raise TaskConflict("task_schema_required")
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            finally:
                connection.close()

    def submit(self, owner, session, request, key, *, prepare, redetection_source=None):
        """Caller holds the client's lease fence throughout this transaction.

        prepare(connection, owner, request) validates upload/model availability and
        returns immutable execution metadata. It must not run inference.
        """
        request = DetectionRequest.model_validate(request.model_dump(mode="json") if isinstance(request, DetectionRequest) else request)
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        payload = request.model_dump(mode="json")
        source = RedetectionSource.model_validate(redetection_source).model_dump(mode="json") if redetection_source is not None else None
        action = "redetect" if source is not None else "detect"
        payload_hash = digest(dict(request=payload, redetection_source=source)) if source is not None else digest(payload)
        with self.connection(write=True) as connection:
            existing = connection.execute("""SELECT request_sha256,response_json FROM idempotency_records
                WHERE owner_user_id=? AND session_id=? AND action=? AND idempotency_key=?""",
                (owner, session, action, key)).fetchone()
            if existing:
                if existing["request_sha256"] != payload_hash:
                    raise TaskConflict("idempotency_conflict")
                return TaskAccepted.model_validate_json(existing["response_json"])
            patient = connection.execute("SELECT is_archived FROM patients WHERE id=? AND owner_user_id=?", (request.patient_id, owner)).fetchone()
            if patient is None:
                raise TaskNotFound("Patient not found")
            if patient["is_archived"]:
                raise TaskConflict("patient_archived")
            if connection.execute("SELECT 1 FROM task_controls WHERE active_slot=1").fetchone():
                raise TaskConflict("task_busy")
            prepared = prepare(connection, owner, request)
            if request.model_dump(mode="json") != payload:
                raise ValueError("Preparation changed the admitted request")
            snapshot = canonical({"request": payload, "prepared": prepared, **({"redetection_source":source} if source is not None else {})})
            task = uuid4().hex
            created = now()
            connection.execute("""INSERT INTO detection_tasks
                (id,owner_user_id,patient_id,status,model_name,parameters_json,created_at)
                VALUES (?,?,?,'queued',?,?,?)""",
                (task, owner, request.patient_id, ",".join(request.model_ids), canonical(payload), created))
            connection.execute("INSERT INTO task_controls VALUES (?,?,?,?,0,1)", (task, owner, session, snapshot))
            persistence = "pending" if request.auto_save else "not_requested"
            connection.executemany("""INSERT INTO task_items
                (task_id,owner_user_id,patient_id,ordinal,upload_id,status,persistence_status)
                VALUES (?,?,?,?,?,'queued',?)""",
                [(task, owner, request.patient_id, ordinal, upload, persistence)
                 for ordinal, upload in enumerate(request.upload_ids)])
            accepted = TaskAccepted(task_id=task, status="queued")
            expires = (datetime.fromisoformat(created) + timedelta(hours=24)).astimezone(timezone.utc).isoformat()
            connection.execute("INSERT INTO idempotency_records VALUES (?,?,?,?,?,?,?,?)",
                               (owner, session, action, key, payload_hash, accepted.model_dump_json(), created, expires))
            return accepted

    def detail(self, owner, task):
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM detection_tasks WHERE id=? AND owner_user_id=?", (task, owner)).fetchone()
            if row is None:
                raise TaskNotFound("Task not found")
            control = connection.execute("SELECT cancel_requested,execution_snapshot_json FROM task_controls WHERE task_id=? AND owner_user_id=?", (task, owner)).fetchone()
            snapshot = json.loads(control["execution_snapshot_json"]) if control else {}
            from .services.task_redetection import validate_redetection_reference
            try:
                source = validate_redetection_reference(connection, owner, row["patient_id"], task, snapshot)
            except (ValueError, KeyError, TypeError) as exc:
                raise TaskConflict("task_schema_required") from exc
            prepared = snapshot.get("prepared", {})
            request = snapshot.get("request", {})
            parameters = None
            required_parameters = ("conf", "iou", "device", "use_clahe", "auto_save")
            if isinstance(request, dict) and set(required_parameters) <= set(request):
                parameters = TaskParameters(**{key: request[key] for key in required_parameters},
                    models=[dict(model_id=model["model_id"], input_size=model.get("imgsz"), class_map=model.get("class_map", {}))
                        for model in prepared.get("models", [])],
                    cuda_available=prepared.get("cuda_available"))
            # Project only explicit public metadata; historical sessions remain internal.
            return TaskDetail(task_id=task, patient_id=row["patient_id"], status=row["status"],
                        cancel_requested=bool(control and control[0]), created_at=row["created_at"],
                        started_at=row["started_at"], completed_at=row["completed_at"],
                        model_ids=snapshot.get("request", {}).get("model_ids", []),
                        resolved_device=prepared.get("resolved_device"), device_notice=prepared.get("device_notice"), parameters=parameters,
                        redetection_source=source,
                        items=current_task_items(connection, owner, row["patient_id"], task))

    def list(self, owner, query: PageQuery, patient_id=None, trashed=False):
        with self.connection() as connection:
            clause = "owner_user_id=?"
            arguments = [owner]
            if patient_id is not None:
                clause += " AND patient_id=?"
                arguments.append(patient_id)
            if connection.execute("SELECT 1 FROM schema_migrations WHERE version=12").fetchone():
                predicate = "EXISTS" if trashed else "NOT EXISTS"
                clause += f""" AND {predicate}(SELECT 1 FROM history_lifecycle h
                    WHERE h.task_id=detection_tasks.id AND h.owner_user_id=detection_tasks.owner_user_id
                    AND h.state='trashed')"""
            elif trashed:
                clause += " AND 0"
            total = connection.execute(f"SELECT COUNT(*) FROM detection_tasks WHERE {clause}", arguments).fetchone()[0]
            rows = connection.execute(f"SELECT id FROM detection_tasks WHERE {clause} ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                                      (*arguments, query.page_size, (query.page - 1) * query.page_size)).fetchall()
            # The process persistence lock keeps these detail reads on one view.
            items = [self.detail(owner, row[0]) for row in rows]
            return Page[TaskDetail](items=items, page=query.page, page_size=query.page_size, total=total)

    def cancel(self, owner, task):
        """Caller holds the current lease fence; completion wins over late cancel."""
        with self.connection(write=True) as connection:
            row = connection.execute("SELECT status FROM detection_tasks WHERE id=? AND owner_user_id=?", (task, owner)).fetchone()
            if row is None:
                raise TaskNotFound("Task not found")
            if row[0] not in TERMINAL:
                changed = connection.execute("UPDATE task_controls SET cancel_requested=1 WHERE task_id=? AND owner_user_id=?", (task, owner))
                if changed.rowcount != 1:
                    raise TaskConflict("task_not_managed")
        return self.detail(owner, task)

    def recover_interrupted(self):
        """Call only while holding the host process lock, before starting a worker."""
        with self.connection(write=True) as connection:
            connection.execute("""UPDATE task_items SET status='interrupted',
                persistence_status=CASE WHEN persistence_status='pending' THEN 'failed' ELSE persistence_status END,
                error_code='process_interrupted' WHERE status IN ('queued','running')""")
            connection.execute("""UPDATE detection_tasks SET status='interrupted',completed_at=?
                WHERE status IN ('queued','running')""", (now(),))
            connection.execute("UPDATE task_controls SET active_slot=NULL WHERE active_slot=1")

    def claim(self):
        with self.connection(write=True) as connection:
            row = connection.execute("""SELECT t.id,t.owner_user_id,c.execution_snapshot_json
                FROM detection_tasks t JOIN task_controls c ON c.task_id=t.id
                WHERE c.active_slot=1 AND t.status='queued'""").fetchone()
            if row is None:
                return None
            connection.execute("UPDATE detection_tasks SET status='running',started_at=? WHERE id=?", (now(), row["id"]))
            snapshot = row["execution_snapshot_json"]
            return Execution(row["id"], row["owner_user_id"], digest(json.loads(snapshot)), snapshot)

    @staticmethod
    def _execution(connection, execution):
        row = connection.execute("""SELECT c.*,t.status FROM task_controls c
            JOIN detection_tasks t ON t.id=c.task_id AND t.owner_user_id=c.owner_user_id
            WHERE c.task_id=? AND c.owner_user_id=?""", (execution.task_id, execution.owner_id)).fetchone()
        if row is None or row["status"] != "running" or row["active_slot"] != 1 or digest(json.loads(row["execution_snapshot_json"])) != execution.snapshot_sha256:
            raise TaskConflict("execution_obsolete")
        return row

    def next_item(self, execution):
        with self.connection(write=True) as connection:
            control = self._execution(connection, execution)
            if connection.execute("SELECT 1 FROM task_items WHERE task_id=? AND status='running'", (execution.task_id,)).fetchone():
                raise TaskConflict("item_still_running")
            if control["cancel_requested"]:
                connection.execute("""UPDATE task_items SET status='cancelled',
                    persistence_status=CASE WHEN persistence_status='pending' THEN 'not_requested' ELSE persistence_status END
                    WHERE task_id=? AND status='queued'""", (execution.task_id,))
            row = connection.execute("SELECT ordinal,upload_id FROM task_items WHERE task_id=? AND status='queued' ORDER BY ordinal LIMIT 1", (execution.task_id,)).fetchone()
            if row:
                connection.execute("UPDATE task_items SET status='running' WHERE task_id=? AND ordinal=?", (execution.task_id, row["ordinal"]))
                return dict(row)
            statuses = [item[0] for item in connection.execute("SELECT status FROM task_items WHERE task_id=?", (execution.task_id,))]
            if all(status == "succeeded" for status in statuses):
                status = "succeeded"
            elif "cancelled" in statuses:
                status = "cancelled"
            elif any(status in {"succeeded", "partial"} for status in statuses):
                status = "partial"
            else:
                status = "failed"
            summary = canonical({state: statuses.count(state) for state in sorted(set(statuses))})
            connection.execute("UPDATE detection_tasks SET status=?,completed_at=?,result_summary_json=? WHERE id=?", (status, now(), summary, execution.task_id))
            connection.execute("UPDATE task_controls SET active_slot=NULL WHERE task_id=?", (execution.task_id,))
            return None

    def finish_item(self, execution, ordinal, *, publish):
        """publish uses this transaction and only the admitted item/context.

        Returns {status, persistence_status, image_id, result_refs, error_code}.
        Callback failure rolls back publication and leaves the item running so
        the worker can record a safe failure without a partial DB publication.
        """
        with self.connection(write=True) as connection:
            self._execution(connection, execution)
            item = connection.execute("SELECT * FROM task_items WHERE task_id=? AND ordinal=? AND status='running'", (execution.task_id, ordinal)).fetchone()
            if item is None:
                raise TaskConflict("item_obsolete")
            result = ItemCompletion.model_validate(publish(connection, execution, dict(item))).model_dump(mode="json")
            if result["persistence_status"] == "not_requested" and item["persistence_status"] == "pending" and result["status"] == "succeeded":
                raise ValueError("Requested persistence was not completed")
            if result["persistence_status"] == "saved" and item["persistence_status"] != "pending":
                raise ValueError("Unrequested case publication")
            if result["status"] == "succeeded" and result["persistence_status"] == "failed":
                raise ValueError("Persistence failure requires partial or failed status")
            refs = result["result_refs"]
            model_ids = [ref["model_id"] for ref in refs["models"]]
            expected_models = execution.snapshot["request"]["model_ids"]
            if len(model_ids) != len(set(model_ids)) or not set(model_ids) <= set(expected_models):
                raise ValueError("Unexpected model results")
            if result["status"] == "succeeded" and set(model_ids) != set(expected_models):
                raise ValueError("Successful item requires all model results")
            for ref in refs["models"]:
                for field, role in (("model_input_asset_id", "model_input"), ("annotated_asset_id", "annotated")):
                    if ref[field] is not None and not connection.execute("""SELECT 1 FROM image_assets
                        WHERE id=? AND owner_user_id=? AND patient_id=? AND task_id=? AND asset_role=?""",
                        (ref[field], execution.owner_id, item["patient_id"], execution.task_id, role)).fetchone():
                        raise ValueError("Result asset does not belong to this item context")
                if not connection.execute("""SELECT 1 FROM raw_results WHERE raw_version=? AND owner_user_id=?
                    AND task_id=? AND image_id=? AND model_id=?""", (ref["raw_version"], execution.owner_id,
                    execution.task_id, result["image_id"], ref["model_id"])).fetchone():
                    raise ValueError("Result does not belong to this item")
                if ref["revision_id"] is not None and not connection.execute(
                        "SELECT 1 FROM review_revisions WHERE revision_id=? AND raw_version=?",
                        (ref["revision_id"], ref["raw_version"])).fetchone():
                    raise ValueError("Revision does not belong to this result")
            if refs["case_id"] is not None and not connection.execute("""SELECT 1 FROM saved_cases
                WHERE case_id=? AND owner_user_id=? AND task_id=? AND image_id=?""",
                (refs["case_id"], execution.owner_id, execution.task_id, result["image_id"])).fetchone():
                raise ValueError("Case does not belong to this item")
            if result["persistence_status"] == "saved" and refs["case_id"] is None:
                raise ValueError("Saved item requires a case reference")
            connection.execute("""UPDATE task_items SET status=?,persistence_status=?,image_id=?,result_refs_json=?,error_code=?
                WHERE task_id=? AND ordinal=?""", (result["status"], result["persistence_status"], result.get("image_id"),
                canonical(result.get("result_refs", {})), result.get("error_code", ""), execution.task_id, ordinal))
