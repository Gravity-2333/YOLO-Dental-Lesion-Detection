"""Execution transitions for the shared report worker, inside store transactions."""
from pathlib import Path

from ..report_store import ReportConflict
from ..review_store import canonical, now
from ..upload_store import safe_managed_path
from .batch_report_records import load_batch_snapshot
from .report_output import remove_failed_output as _remove_failed_output
from .task_preparation import file_sha256


def available(connection):
    return connection.execute("SELECT 1 FROM schema_migrations WHERE version=13").fetchone() is not None


def claim(connection):
    row = connection.execute("SELECT * FROM batch_report_jobs WHERE active_slot=1 AND status='queued'").fetchone()
    if row is None:
        return None
    load_batch_snapshot(connection, row)
    connection.execute("UPDATE batch_report_jobs SET status='running',started_at=? WHERE id=?", (now(), row["id"]))
    return dict(row, job_kind="batch")


def execution_snapshot(connection, execution):
    row = connection.execute("""SELECT * FROM batch_report_jobs
        WHERE id=? AND owner_user_id=? AND status='running'""",
        (execution["id"], execution["owner_user_id"])).fetchone()
    if row is None or row["snapshot_sha256"] != execution["snapshot_sha256"]:
        raise ReportConflict("report_state_conflict")
    return load_batch_snapshot(connection, row)


def finish(connection, root, execution, path):
    payload = execution_snapshot(connection, execution)
    report = execution["id"]
    relative = f"reports/versioned-batches/{report}/report.{execution['report_format']}"
    expected = safe_managed_path(root, relative)
    if Path(path).resolve() != expected.resolve() or not expected.is_file():
        raise ValueError("Unexpected batch report output")
    checksum, size = file_sha256(expected), expected.stat().st_size
    connection.execute("""INSERT INTO report_assets
        (id,owner_user_id,patient_id,task_id,file_name,report_format,storage_key,model_version,created_at)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (report, execution["owner_user_id"], payload["patient_id"], payload["task_id"], expected.name,
         execution["report_format"], relative, canonical([item["model"] for item in payload["snapshots"]]), now()))
    connection.execute("""UPDATE batch_report_jobs SET status='succeeded',active_slot=NULL,
        asset_id=?,file_sha256=?,byte_size=?,completed_at=? WHERE id=?""", (report, checksum, size, now(), report))


def fail(connection, execution):
    return connection.execute("""UPDATE batch_report_jobs SET status='failed',active_slot=NULL,
        error_code='report_generation_failed',completed_at=?
        WHERE id=? AND owner_user_id=? AND status='running' AND snapshot_sha256=?""",
        (now(), execution["id"], execution["owner_user_id"], execution["snapshot_sha256"])).rowcount


def remove_failed_output(connection, root, execution):
    _remove_failed_output(connection, root, execution, batch=True)


def recover_interrupted(connection, root):
    connection.execute("""UPDATE batch_report_jobs SET status='interrupted',active_slot=NULL,
        error_code='process_interrupted',completed_at=? WHERE status IN ('queued','running')""", (now(),))
    # Retry cleanup after a previous permission failure as well. Never scan
    # directories for unknown IDs or delete unrecognized files recursively.
    for row in connection.execute("""SELECT * FROM batch_report_jobs
        WHERE status IN ('failed','interrupted') AND asset_id IS NULL""").fetchall():
        remove_failed_output(connection, root, row)
