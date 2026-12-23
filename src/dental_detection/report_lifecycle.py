"""Recoverable report deletion, independent of report generation and file retention."""
from .edit_lease import LeaseIdentity
from .report_store import ReportConflict, ReportStore
from .review_store import ReviewNotFound, digest, now


class ReportLifecycle:
    def __init__(self, root, leases):
        self.store = ReportStore(root)
        self.leases = leases

    @staticmethod
    def _context(connection, owner, report):
        if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=11").fetchone():
            raise ReportConflict("report_recycle_schema_required")
        from .services.batch_report_execution import available
        if available(connection):
            batch = connection.execute("""SELECT id,status,lifecycle_state AS state,
                lifecycle_revision AS revision,lifecycle_updated_at AS updated_at
                FROM batch_report_jobs WHERE id=? AND owner_user_id=?""", (report, owner)).fetchone()
            if batch is not None:
                return batch, "batch", batch
        row = connection.execute("SELECT id,status FROM report_jobs WHERE id=? AND owner_user_id=?",
                                 (report, owner)).fetchone()
        column = "job_id"
        if row is None:
            row = connection.execute("""SELECT a.id,'succeeded' AS status FROM report_assets a
                WHERE a.id=? AND a.owner_user_id=? AND NOT EXISTS
                (SELECT 1 FROM report_jobs j WHERE j.asset_id=a.id OR j.id=a.id)""",
                (report, owner)).fetchone()
            column = "legacy_asset_id"
        if row is None:
            raise ReviewNotFound("Report not found")
        state = connection.execute(f"SELECT * FROM report_lifecycle WHERE {column}=? AND owner_user_id=?",
                                   (report, owner)).fetchone()
        return row, column, state

    @staticmethod
    def _result(report, state):
        return dict(report_id=report, state=state["state"] if state else "active",
                    revision=state["revision"] if state else 0,
                    updated_at=state["updated_at"] if state else None)

    def state(self, owner, report):
        with self.store.connection() as connection:
            _, _, state = self._context(connection, owner, report)
            return self._result(report, state)

    def change(self, identity, epoch, report, *, expected_revision, trashed):
        if not isinstance(identity, LeaseIdentity):
            raise PermissionError("Authenticated lease required")
        if type(expected_revision) is not int or expected_revision < 0 or type(trashed) is not bool:
            raise ValueError("Invalid report recycle command")
        with self.leases.fenced_write(identity, epoch), self.store.connection(True) as connection:
            row, column, previous = self._context(connection, identity.owner_id, report)
            version = previous["revision"] if previous else 0
            if version != expected_revision:
                raise ReportConflict("report_recycle_conflict")
            if row["status"] in ("queued", "running"):
                raise ReportConflict("report_in_progress")
            state = "trashed" if trashed else "active"
            if (previous["state"] if previous else "active") == state:
                return self._result(report, previous)
            stamp = now()
            if column == "batch":
                connection.execute("""UPDATE batch_report_jobs SET lifecycle_state=?,
                    lifecycle_revision=?,lifecycle_updated_at=? WHERE id=? AND owner_user_id=?""",
                    (state, version + 1, stamp, report, identity.owner_id))
                return dict(report_id=report, state=state, revision=version + 1, updated_at=stamp)
            entry = digest(dict(owner=identity.owner_id, kind=column, report=report))
            connection.execute("""INSERT INTO report_lifecycle
                (entry_id,owner_user_id,job_id,legacy_asset_id,state,revision,updated_at)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(entry_id) DO UPDATE SET
                state=excluded.state,revision=excluded.revision,updated_at=excluded.updated_at""",
                (entry, identity.owner_id, report if column == "job_id" else None,
                 report if column == "legacy_asset_id" else None, state, version + 1, stamp))
            return dict(report_id=report, state=state, revision=version + 1, updated_at=stamp)
