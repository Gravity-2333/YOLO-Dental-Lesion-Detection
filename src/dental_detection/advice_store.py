"""Durable advice snapshots; late completion never replaces another version."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import json

from .review_store import ReviewStore, ReviewNotFound, ReviewConflict, canonical, digest, now
from .schemas.advice import AdviceRequest, AdviceAccepted, AdviceDetail
from .schemas.common import Page
from .services.result_versions import ResultVersions


class AdviceConflict(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class AdviceStore:
    def __init__(self, root):
        self.reviews = ReviewStore(root)

    @contextmanager
    def connection(self, write=False):
        with self.reviews.connection(write) as connection:
            if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=8").fetchone():
                raise AdviceConflict("advice_schema_required")
            yield connection

    def submit(self, owner, session, request, key, advice_id, options):
        """Caller pre-registers private execution config and holds a lease fence."""
        request = AdviceRequest.model_validate(request.model_dump(mode="json") if isinstance(request, AdviceRequest) else request)
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        payload_hash = digest(request.model_dump(mode="json"))
        with self.connection(True) as connection:
            row = connection.execute("""SELECT request_sha256,response_json FROM idempotency_records
                WHERE owner_user_id=? AND session_id=? AND action='advice' AND idempotency_key=?""", (owner, session, key)).fetchone()
            if row:
                if row[0] != payload_hash:
                    raise AdviceConflict("idempotency_conflict")
                return AdviceAccepted.model_validate_json(row[1])
            if connection.execute("SELECT 1 FROM advice_jobs WHERE active_slot=1").fetchone():
                raise AdviceConflict("task_busy")
            bound = ResultVersions.bind(connection, owner, task_id=request.task_id, image_id=request.image_id,
                                        model_id=request.model_id, target=request.target)
            snapshot, stamp = bound.payload, now()
            connection.execute("""INSERT INTO advice_jobs
                (id,owner_user_id,patient_id,task_id,image_id,model_id,source,raw_version,revision_id,
                 requested_mode,status,snapshot_json,snapshot_sha256,options_json,active_slot,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,'queued',?,?,?,1,?)""",
                (advice_id, owner, snapshot["patient_id"], request.task_id, request.image_id, request.model_id,
                 request.target.source, snapshot["raw_version"], snapshot["target"].get("revision_id"), request.mode,
                 bound.payload_json, digest(snapshot), canonical(options), stamp))
            accepted = AdviceAccepted(advice_id=advice_id, status="queued")
            expires = (datetime.fromisoformat(stamp) + timedelta(hours=24)).isoformat()
            connection.execute("INSERT INTO idempotency_records VALUES (?,?,'advice',?,?,?,?,?)",
                               (owner, session, key, payload_hash, accepted.model_dump_json(), stamp, expires))
            return accepted

    @staticmethod
    def snapshot(row):
        snapshot = json.loads(row["snapshot_json"])
        if digest(snapshot) != row["snapshot_sha256"] or any(snapshot[key] != row[column] for key, column in
                (("owner_id", "owner_user_id"), ("patient_id", "patient_id"), ("task_id", "task_id"),
                 ("image_id", "image_id"), ("model_id", "model_id"), ("raw_version", "raw_version"))):
            raise ReviewConflict("Advice snapshot mismatch")
        expected = {"source": row["source"]}
        expected["raw_version" if row["source"] == "raw" else "revision_id"] = row["raw_version"] if row["source"] == "raw" else row["revision_id"]
        if snapshot["target"] != expected:
            raise ReviewConflict("Advice target mismatch")
        return snapshot

    def detail(self, owner, advice):
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM advice_jobs WHERE id=? AND owner_user_id=?", (advice, owner)).fetchone()
            if row is None:
                raise ReviewNotFound("Advice not found")
            return self._detail(connection, row)

    def _detail(self, connection, row):
        snapshot = self.snapshot(row)
        return AdviceDetail(
            advice_id=row["id"], patient_id=row["patient_id"], task_id=row["task_id"],
            image_id=row["image_id"], model_id=row["model_id"], target=snapshot["target"],
            requested_mode=row["requested_mode"], provider=row["provider"], status=row["status"],
            text=row["text"], warning_code=row["warning_code"], created_at=row["created_at"],
            completed_at=row["completed_at"],
            stale=ResultVersions.stale(connection, row["owner_user_id"], row["raw_version"], snapshot["target"]),
        )

    def list(self, owner, query, *, task_id=None, image_id=None, model_id=None):
        clause, params = "owner_user_id=?", [owner]
        for name, value in (("task_id", task_id), ("image_id", image_id), ("model_id", model_id)):
            if value is not None:
                clause += f" AND {name}=?"
                params.append(value)
        with self.connection() as connection:
            total = connection.execute(f"SELECT COUNT(*) FROM advice_jobs WHERE {clause}", params).fetchone()[0]
            offset = (query.page - 1) * query.page_size
            items = []
            if offset < total:
                rows = connection.execute(
                    f"SELECT * FROM advice_jobs WHERE {clause} ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                    (*params, query.page_size, offset),
                )
                items = [self._detail(connection, row) for row in rows]
            return Page[AdviceDetail](items=items, total=total, page=query.page, page_size=query.page_size)

    def recover_interrupted(self):
        with self.connection(True) as connection:
            connection.execute("""UPDATE advice_jobs SET status='interrupted',active_slot=NULL,warning_code='process_interrupted',completed_at=?
                WHERE status IN ('queued','running')""", (now(),))

    def claim(self):
        with self.connection(True) as connection:
            row = connection.execute("SELECT * FROM advice_jobs WHERE active_slot=1 AND status='queued'").fetchone()
            if row is None:
                return None
            self.snapshot(row)
            connection.execute("UPDATE advice_jobs SET status='running',started_at=? WHERE id=?", (now(), row["id"]))
            return dict(row)

    def finish(self, execution, result):
        if result["provider"] not in {"local", "ai"} or result.get("warning_code", "") not in {"", "ai_failed", "ai_unavailable"}:
            raise ValueError("Invalid advice generation result")
        if not isinstance(result["text"], str) or not result["text"].strip() or len(result["text"]) > 40_000:
            raise ValueError("Invalid advice text")
        with self.connection(True) as connection:
            row = connection.execute("SELECT * FROM advice_jobs WHERE id=? AND owner_user_id=? AND status='running'",
                                     (execution["id"], execution["owner_user_id"])).fetchone()
            if row is None or row["snapshot_sha256"] != execution["snapshot_sha256"]:
                raise AdviceConflict("advice_state_conflict")
            self.snapshot(row)
            connection.execute("""UPDATE advice_jobs SET status='succeeded',active_slot=NULL,provider=?,text=?,warning_code=?,completed_at=? WHERE id=?""",
                               (result["provider"], result["text"], result.get("warning_code", ""), now(), row["id"]))

    def fail(self, execution):
        with self.connection(True) as connection:
            connection.execute("""UPDATE advice_jobs SET status='failed',active_slot=NULL,warning_code='advice_generation_failed',completed_at=?
                WHERE id=? AND owner_user_id=? AND status='running' AND snapshot_sha256=?""",
                (now(), execution["id"], execution["owner_user_id"], execution["snapshot_sha256"]))

    @staticmethod
    def report_payload(connection, owner, advice_id, bound):
        if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=8").fetchone():
            raise AdviceConflict("advice_schema_required")
        row = connection.execute("SELECT * FROM advice_jobs WHERE id=? AND owner_user_id=?", (advice_id, owner)).fetchone()
        if row is None:
            raise ReviewNotFound("Advice not found")
        snapshot = AdviceStore.snapshot(row)
        if row["status"] != "succeeded" or any(snapshot[key] != bound[key] for key in ("target", "raw_version", "task_id", "image_id", "model_id")):
            raise AdviceConflict("advice_version_conflict")
        return dict(advice_id=advice_id, target=snapshot["target"], provider=row["provider"], text=row["text"],
                    warning_code=row["warning_code"], created_at=row["created_at"], completed_at=row["completed_at"])
