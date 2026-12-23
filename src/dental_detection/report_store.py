"""Durable report admission and exact source bindings, independent of client leases."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from pathlib import Path
from uuid import uuid4

from .review_store import ReviewStore, ReviewConflict, ReviewNotFound, canonical, digest, now
from .schemas.reports import ReportRequest, ReportAccepted, ReportDetail
from .schemas.common import Page, PageQuery
from .services.report_output import remove_failed_output
from .services.result_versions import ResultVersions
from .services.task_preparation import file_sha256
from .upload_store import safe_managed_path


class ReportConflict(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class ReportStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.reviews = ReviewStore(root)

    @contextmanager
    def connection(self, write=False):
        with self.reviews.connection(write) as connection:
            if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=7").fetchone():
                raise ReportConflict("report_schema_required")
            yield connection

    def submit(self, owner, session, request, key):
        """Host adapter holds a lease fence across this complete admission."""
        request = ReportRequest.model_validate(request.model_dump(mode="json") if isinstance(request, ReportRequest) else request)
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        payload_hash = digest(request.model_dump(mode="json", exclude_none=True))
        with self.connection(True) as connection:
            existing = connection.execute("""SELECT request_sha256,response_json FROM idempotency_records
                WHERE owner_user_id=? AND session_id=? AND action='report' AND idempotency_key=?""",
                (owner, session, key)).fetchone()
            if existing:
                if existing[0] != payload_hash:
                    raise ReportConflict("idempotency_conflict")
                return ReportAccepted.model_validate_json(existing[1])
            if connection.execute("SELECT 1 FROM report_jobs WHERE active_slot=1").fetchone():
                raise ReportConflict("task_busy")
            from .services.batch_report_execution import available
            if available(connection) and connection.execute("SELECT 1 FROM batch_report_jobs WHERE active_slot=1").fetchone():
                raise ReportConflict("task_busy")
            bound = ResultVersions.bind(connection, owner, task_id=request.task_id, image_id=request.image_id,
                                        model_id=request.model_id, target=request.target)
            snapshot = bound.payload
            if request.advice_id is not None:
                from .advice_store import AdviceStore
                snapshot["advice"] = AdviceStore.report_payload(connection, owner, request.advice_id, snapshot)
            report, stamp = uuid4().hex, now()
            connection.execute("""INSERT INTO report_jobs
                (id,owner_user_id,patient_id,task_id,image_id,model_id,source,raw_version,revision_id,
                 report_format,status,snapshot_json,snapshot_sha256,active_slot,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,'queued',?,?,1,?)""",
                (report, owner, snapshot["patient_id"], request.task_id, request.image_id, request.model_id,
                 request.target.source, snapshot["raw_version"], snapshot["target"].get("revision_id"),
                 request.format, canonical(snapshot), digest(snapshot), stamp))
            if request.advice_id is not None:
                connection.execute("UPDATE report_jobs SET advice_id=? WHERE id=?", (request.advice_id, report))
            accepted = ReportAccepted(report_id=report, status="queued")
            expires = (datetime.fromisoformat(stamp) + timedelta(hours=24)).isoformat()
            connection.execute("INSERT INTO idempotency_records VALUES (?,?,'report',?,?,?,?,?)",
                               (owner, session, key, payload_hash, accepted.model_dump_json(), stamp, expires))
            return accepted

    def submit_batch(self, owner, session, request, key):
        from .services.batch_report_records import admit_batch_report
        with self.connection(True) as connection:
            return admit_batch_report(connection, owner, session, request, key)

    @staticmethod
    def _snapshot(row):
        snapshot = json.loads(row["snapshot_json"])
        if digest(snapshot) != row["snapshot_sha256"] or any(snapshot[field] != row[column] for field, column in
                (("owner_id", "owner_user_id"), ("patient_id", "patient_id"), ("task_id", "task_id"),
                 ("image_id", "image_id"), ("model_id", "model_id"), ("raw_version", "raw_version"))):
            raise ReviewConflict("Report execution snapshot mismatch")
        target = {"source": row["source"]}
        target["raw_version" if row["source"] == "raw" else "revision_id"] = row["raw_version"] if row["source"] == "raw" else row["revision_id"]
        if snapshot["target"] != target:
            raise ReviewConflict("Report target mismatch")
        return snapshot

    def detail(self, owner, report):
        with self.connection() as connection:
            from .services.batch_report_queries import detail_if_present
            batch_detail = detail_if_present(connection, owner, report)
            if batch_detail is not None:
                return batch_detail
            row = connection.execute("SELECT * FROM report_jobs WHERE id=? AND owner_user_id=?", (report, owner)).fetchone()
            if row is None:
                legacy = connection.execute("SELECT * FROM report_assets WHERE id=? AND owner_user_id=?", (report, owner)).fetchone()
                if legacy is None:
                    raise ReviewNotFound("Report not found")
                return ReportDetail(report_id=report, patient_id=legacy["patient_id"], task_id=legacy["task_id"],
                                    format=legacy["report_format"], status="succeeded", capability="legacy_unbound",
                                    created_at=legacy["created_at"], completed_at=legacy["created_at"])
            snapshot = self._snapshot(row)
            return ReportDetail(report_id=report, patient_id=row["patient_id"], task_id=row["task_id"],
                                image_id=row["image_id"], model_id=row["model_id"], target=snapshot["target"],
                                format=row["report_format"], status=row["status"],
                                stale=ResultVersions.stale(connection, owner, row["raw_version"], snapshot["target"]),
                                error_code=row["error_code"], created_at=row["created_at"], completed_at=row["completed_at"],
                                advice_id=snapshot.get("advice", {}).get("advice_id"))

    def list(self, owner, query: PageQuery, trashed=False):
        with self.connection() as connection:
            from .services.batch_report_execution import available
            has_batch = available(connection)
            parameters = [owner, owner]
            source = """SELECT id,created_at FROM report_jobs WHERE owner_user_id=?
                UNION ALL SELECT a.id,a.created_at FROM report_assets a WHERE a.owner_user_id=?
                AND NOT EXISTS(SELECT 1 FROM report_jobs j WHERE j.id=a.id OR j.asset_id=a.id)"""
            if has_batch:
                source += " AND NOT EXISTS(SELECT 1 FROM batch_report_jobs b WHERE b.id=a.id OR b.asset_id=a.id)"
            if connection.execute("SELECT 1 FROM schema_migrations WHERE version=11").fetchone():
                predicate = "EXISTS" if trashed else "NOT EXISTS"
                source = f"""SELECT r.* FROM ({source}) r WHERE {predicate}
                    (SELECT 1 FROM report_lifecycle l WHERE l.state='trashed'
                     AND (l.job_id=r.id OR l.legacy_asset_id=r.id))"""
            elif trashed:
                return Page[ReportDetail](items=[], total=0, page=query.page, page_size=query.page_size)
            if has_batch:
                source += " UNION ALL SELECT id,created_at FROM batch_report_jobs WHERE owner_user_id=? AND lifecycle_state=?"
                parameters.extend((owner, "trashed" if trashed else "active"))
            total = connection.execute(f"SELECT COUNT(*) FROM ({source})", parameters).fetchone()[0]
            rows = connection.execute(f"SELECT * FROM ({source}) ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                                      (*parameters, query.page_size, (query.page - 1) * query.page_size)).fetchall()
            return Page[ReportDetail](items=[self.detail(owner, row[0]) for row in rows], total=total,
                                      page=query.page, page_size=query.page_size)

    def recover_interrupted(self):
        with self.connection(True) as connection:
            connection.execute("""UPDATE report_jobs SET status='interrupted',active_slot=NULL,
                error_code='process_interrupted',completed_at=? WHERE status IN ('queued','running')""", (now(),))
            for row in connection.execute("""SELECT id,owner_user_id,snapshot_sha256,report_format FROM report_jobs
                    WHERE status IN ('failed','interrupted') AND asset_id IS NULL"""):
                remove_failed_output(connection, self.root, row, batch=False)
            from .services.batch_report_execution import available, recover_interrupted
            if available(connection):
                recover_interrupted(connection, self.root)

    def claim(self):
        with self.connection(True) as connection:
            from .services import batch_report_execution as batch
            has_batch = batch.available(connection)
            if (connection.execute("SELECT 1 FROM report_jobs WHERE status='running'").fetchone()
                    or has_batch and connection.execute("SELECT 1 FROM batch_report_jobs WHERE status='running'").fetchone()):
                return None
            row = connection.execute("SELECT * FROM report_jobs WHERE active_slot=1 AND status='queued'").fetchone()
            if row is None:
                return batch.claim(connection) if has_batch else None
            self._snapshot(row)
            connection.execute("UPDATE report_jobs SET status='running',started_at=? WHERE id=?", (now(), row["id"]))
            return dict(row)

    def execution_snapshot(self, execution):
        if execution.get("job_kind") == "batch":
            from .services.batch_report_execution import execution_snapshot
            with self.connection() as connection:
                return execution_snapshot(connection, execution)
        return self._snapshot(execution)

    def finish(self, execution, path):
        if execution.get("job_kind") == "batch":
            from .services.batch_report_execution import finish
            with self.connection(True) as connection:
                return finish(connection, self.root, execution, path)
        report, owner = execution["id"], execution["owner_user_id"]
        relative = f"reports/versioned/{report}/report.{execution['report_format']}"
        expected = safe_managed_path(self.root, relative)
        if Path(path).resolve() != expected.resolve() or not expected.is_file():
            raise ValueError("Unexpected report output")
        checksum, size = file_sha256(expected), expected.stat().st_size
        with self.connection(True) as connection:
            row = connection.execute("SELECT * FROM report_jobs WHERE id=? AND owner_user_id=? AND status='running'", (report, owner)).fetchone()
            if row is None or row["snapshot_sha256"] != execution["snapshot_sha256"]:
                raise ReportConflict("report_state_conflict")
            snapshot = self._snapshot(row)
            connection.execute("""INSERT INTO report_assets
                (id,owner_user_id,patient_id,task_id,file_name,report_format,storage_key,model_version,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)""", (report, owner, row["patient_id"], row["task_id"], expected.name,
                row["report_format"], relative, canonical(snapshot["model"]), now()))
            connection.execute("""UPDATE report_jobs SET status='succeeded',active_slot=NULL,asset_id=?,
                file_sha256=?,byte_size=?,completed_at=? WHERE id=?""", (report, checksum, size, now(), report))

    def fail(self, execution):
        if execution.get("job_kind") == "batch":
            from .services.batch_report_execution import fail
            with self.connection(True) as connection:
                changed = fail(connection, execution)
                if changed:
                    remove_failed_output(connection, self.root, execution, batch=True)
            return
        with self.connection(True) as connection:
            changed = connection.execute("""UPDATE report_jobs SET status='failed',active_slot=NULL,error_code='report_generation_failed',completed_at=?
                WHERE id=? AND owner_user_id=? AND status='running' AND snapshot_sha256=?""",
                (now(), execution["id"], execution["owner_user_id"], execution["snapshot_sha256"])).rowcount
            if changed:
                remove_failed_output(connection, self.root, execution, batch=False)
