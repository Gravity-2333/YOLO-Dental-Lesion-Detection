"""Save admitted inference results without submitting or replacing review drafts."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from ..case_publication import publish_review_case
from ..edit_lease import LeaseIdentity
from ..review_store import canonical, digest, now, ReviewConflict
from ..schemas.cases import SaveCaseRequest, CaseSummary
from ..schemas.detection import TaskResultRefs
from ..schemas.reports import RawSource, ReviewedSource
from ..schemas.review import FormalResult
from ..task_store import TaskStore, TaskConflict, TaskNotFound
from .case_queries import summary
from .result_versions import ResultVersions


class CaseCommands:
    def __init__(self, root, leases):
        self.store = TaskStore(root)
        self.leases = leases

    def save(self, identity, epoch, body, key):
        if not isinstance(identity, LeaseIdentity):
            raise PermissionError("Authenticated case identity required")
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        body = SaveCaseRequest.model_validate(body.model_dump(mode="json"))
        payload_hash = digest(body.model_dump(mode="json"))
        owner = identity.owner_id
        with self.leases.fenced_write(identity, epoch):
            with self.store.connection(write=True) as connection:
                user = connection.execute("SELECT role,is_active FROM users WHERE id=?", (owner,)).fetchone()
                if user is None or user["role"] != "owner" or not user["is_active"]:
                    raise PermissionError("Active workspace owner required")
                from ..case_lifecycle import require_case_writable
                require_case_writable(connection, owner, body.task_id, body.image_id)
                scope = (owner, identity.session_id, "case:save", key)
                prior = connection.execute("""SELECT * FROM idempotency_records
                    WHERE owner_user_id=? AND session_id=? AND action=? AND idempotency_key=?""", scope).fetchone()
                if prior is not None:
                    if datetime.fromisoformat(prior["expires_at"]) > datetime.now(timezone.utc):
                        if prior["request_sha256"] != payload_hash:
                            raise TaskConflict("idempotency_conflict")
                        return CaseSummary.model_validate_json(prior["response_json"])
                    connection.execute("DELETE FROM idempotency_records WHERE owner_user_id=? AND session_id=? AND action=? AND idempotency_key=?", scope)
                item = connection.execute("""SELECT * FROM task_items WHERE task_id=? AND image_id=?
                    AND owner_user_id=?""", (body.task_id, body.image_id, owner)).fetchone()
                if item is None:
                    raise TaskNotFound("Task image not found")
                if item["status"] not in {"succeeded", "partial"}:
                    raise TaskConflict("item_obsolete")
                refs = TaskResultRefs.model_validate_json(item["result_refs_json"])
                if body.model_id not in {ref.model_id for ref in refs.models}:
                    raise TaskNotFound("Model result not found")
                rows = connection.execute("""SELECT * FROM raw_results WHERE owner_user_id=?
                    AND task_id=? AND image_id=? AND patient_id=? ORDER BY model_id""",
                    (owner, body.task_id, body.image_id, item["patient_id"])).fetchall()
                if {(r["model_id"], r["raw_version"]) for r in rows} != {(r.model_id, r.raw_version) for r in refs.models}:
                    raise ReviewConflict("Task results do not match immutable originals")
                if len(rows) != len(refs.models):
                    raise ReviewConflict("Duplicate task result references")
                drafts = {row["raw_version"]: connection.execute("SELECT * FROM review_drafts WHERE raw_version=?", (row["raw_version"],)).fetchone() for row in rows}
                if not body.preserve_draft and any(draft is not None and draft["state"] == "active" for draft in drafts.values()):
                    raise TaskConflict("draft_pending")
                existing = connection.execute("SELECT case_id FROM saved_cases WHERE owner_user_id=? AND task_id=? AND image_id=?", (owner, body.task_id, body.image_id)).fetchone()
                revisions = {}
                for row in rows:
                    version = row["raw_version"]
                    draft = drafts[version]
                    revision = draft["base_revision_id"] if draft else None
                    published = connection.execute("SELECT revision_id FROM case_results WHERE raw_version=?", (version,)).fetchone()
                    if published is not None and published[0] != revision:
                        raise ReviewConflict("Published case and formal base disagree")
                    target = ReviewedSource(source="reviewed", revision_id=revision) if revision else RawSource(source="raw", raw_version=version)
                    bound = ResultVersions.bind(connection, owner, task_id=body.task_id, image_id=body.image_id, model_id=row["model_id"], target=target).payload
                    if revision:
                        stored = connection.execute("SELECT payload_json FROM review_revisions WHERE revision_id=? AND raw_version=?", (revision, version)).fetchone()
                        formal = FormalResult.model_validate_json(stored[0])
                    else:
                        stamp = now()
                        boxes = sorted(bound["boxes"], key=lambda box: box["box_id"])
                        formal = FormalResult(revision=dict(revision_id=uuid4().hex, raw_version=version,
                            parent_revision_id=None, review_status="unreviewed", all_confirmed=False, created_at=stamp), boxes=boxes)
                        revision = formal.revision.revision_id
                        connection.execute("INSERT INTO review_revisions VALUES (?,?,NULL,?,?,'user',?)",
                            (revision, version, digest(dict(boxes=boxes, review_status="unreviewed", all_confirmed=False)), canonical(formal.model_dump(mode="json")), stamp))
                        if draft is None:
                            connection.execute("INSERT INTO review_drafts VALUES (?,0,?,?,'submitted',?)",
                                (version, revision, canonical(dict(boxes=boxes, all_confirmed=False)), stamp))
                        else:
                            # Keep payload/state intact; fence clients holding the previous base.
                            connection.execute("UPDATE review_drafts SET base_revision_id=?,draft_revision=draft_revision+1,updated_at=? WHERE raw_version=?", (revision, stamp, version))
                    if publish_review_case(connection, formal) is not True:
                        raise ReviewConflict("Case publication did not complete")
                    revisions[version] = revision
                case = connection.execute("SELECT * FROM saved_cases WHERE owner_user_id=? AND task_id=? AND image_id=?", (owner, body.task_id, body.image_id)).fetchone()
                if existing is None:
                    connection.execute("UPDATE saved_cases SET title=?,note=? WHERE case_id=?", (body.title, body.note, case["case_id"]))
                for ref in refs.models:
                    ref.revision_id = revisions[ref.raw_version]
                refs.case_id = case["case_id"]
                self._saved(connection, owner, body.task_id, item, refs)
                result = summary(connection.execute("SELECT * FROM saved_cases WHERE case_id=? AND owner_user_id=?", (case["case_id"], owner)).fetchone())
                expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
                connection.execute("INSERT INTO idempotency_records VALUES (?,?,?,?,?,?,?,?)",
                    (*scope, payload_hash, canonical(result.model_dump(mode="json")), now(), expires))
                return result

    @staticmethod
    def _saved(connection, owner, task, item, refs):
        status, error = item["status"], item["error_code"]
        if error == "case_save_failed":
            control = connection.execute("SELECT execution_snapshot_json FROM task_controls WHERE task_id=? AND owner_user_id=?", (task, owner)).fetchone()
            expected = set(json.loads(control[0])["request"]["model_ids"])
            complete = {ref.model_id for ref in refs.models} == expected
            status, error = ("succeeded", "") if complete else ("partial", "model_inference_failed")
        connection.execute("""UPDATE task_items SET persistence_status='saved',result_refs_json=?,status=?,error_code=?
            WHERE task_id=? AND owner_user_id=? AND ordinal=?""", (canonical(refs.model_dump(mode="json")), status, error, task, owner, item["ordinal"]))
        task_row = connection.execute("SELECT status FROM detection_tasks WHERE id=? AND owner_user_id=?", (task, owner)).fetchone()
        if task_row[0] in {"succeeded", "partial", "failed"}:
            statuses = [row[0] for row in connection.execute("SELECT status FROM task_items WHERE task_id=? AND owner_user_id=?", (task, owner))]
            status = "succeeded" if all(value == "succeeded" for value in statuses) else "cancelled" if "cancelled" in statuses else "partial" if any(value in {"succeeded", "partial"} for value in statuses) else "failed"
            counts = canonical({state: statuses.count(state) for state in sorted(set(statuses))})
            connection.execute("UPDATE detection_tasks SET status=?,result_summary_json=? WHERE id=? AND owner_user_id=?", (status, counts, task, owner))
