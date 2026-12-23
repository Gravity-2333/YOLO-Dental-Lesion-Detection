"""Explicit v6-to-v7 report jobs and immutable version bindings."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

REPORT_SCHEMA_VERSION = 7
REPORT_TABLES = ("report_jobs",)
REPORT_DDL = (
    "CREATE UNIQUE INDEX raw_report_context ON raw_results(raw_version,owner_user_id,task_id,image_id,model_id)",
    """CREATE TABLE report_jobs (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        image_id TEXT NOT NULL,
        model_id TEXT NOT NULL,
        source TEXT NOT NULL CHECK(source IN ('raw','reviewed')),
        raw_version TEXT NOT NULL,
        revision_id TEXT,
        report_format TEXT NOT NULL CHECK(report_format IN ('zip','docx','png')),
        status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed','interrupted')),
        snapshot_json TEXT NOT NULL,
        snapshot_sha256 TEXT NOT NULL,
        active_slot INTEGER UNIQUE CHECK(active_slot IS NULL OR active_slot=1),
        asset_id TEXT UNIQUE REFERENCES report_assets(id) ON DELETE RESTRICT,
        file_sha256 TEXT,
        byte_size INTEGER CHECK(byte_size IS NULL OR byte_size>=0),
        error_code TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        CHECK((status IN ('queued','running') AND active_slot IS NOT NULL AND active_slot=1) OR
              (status NOT IN ('queued','running') AND active_slot IS NULL)),
        CHECK((status='succeeded' AND asset_id IS NOT NULL AND file_sha256 IS NOT NULL AND byte_size IS NOT NULL) OR
              (status!='succeeded' AND asset_id IS NULL AND file_sha256 IS NULL AND byte_size IS NULL)),
        CHECK((source='raw' AND revision_id IS NULL) OR (source='reviewed' AND revision_id IS NOT NULL)),
        FOREIGN KEY(image_id,owner_user_id,patient_id,task_id)
          REFERENCES image_assets(id,owner_user_id,patient_id,task_id) ON DELETE RESTRICT,
        FOREIGN KEY(raw_version,owner_user_id,task_id,image_id,model_id)
          REFERENCES raw_results(raw_version,owner_user_id,task_id,image_id,model_id) ON DELETE RESTRICT,
        FOREIGN KEY(revision_id,raw_version)
          REFERENCES review_revisions(revision_id,raw_version) ON DELETE RESTRICT
    )""",
    "CREATE INDEX report_jobs_owner_created ON report_jobs(owner_user_id,created_at DESC,id)",
)


def migrate_report_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions in (list(range(1, 8)), list(range(1, 9))):
                if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_jobs'").fetchone() or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Report schema is incomplete")
                if versions[-1] >= 8 and (not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='advice_jobs'").fetchone()
                        or "advice_id" not in {row[1] for row in connection.execute("PRAGMA table_info(report_jobs)")}):
                    raise ReviewMigrationError("Advice schema is incomplete")
                return MigrationResult(versions[-1], False, None)
        if versions != list(range(1, 7)):
            raise ReviewMigrationError("Report migration requires a contiguous v6 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_report_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != list(range(1, 7)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in REPORT_DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (7,?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Report migration foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(7, True, backup)
