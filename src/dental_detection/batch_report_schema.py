"""v13 schema definitions for batch report jobs and every selected version.

Migration/startup integration is intentionally separate. Importing this module
does not create tables or upgrade any workspace.
"""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

BATCH_REPORT_SCHEMA_VERSION = 13
BATCH_REPORT_TABLES = ("batch_report_jobs", "batch_report_results")

DDL = (
    """CREATE TABLE batch_report_jobs (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        report_format TEXT NOT NULL CHECK(report_format IN ('zip','docx')),
        status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed','interrupted')),
        snapshot_json TEXT NOT NULL,
        snapshot_sha256 TEXT NOT NULL CHECK(length(snapshot_sha256)=64),
        active_slot INTEGER UNIQUE CHECK(active_slot IS NULL OR active_slot=1),
        asset_id TEXT UNIQUE REFERENCES report_assets(id) ON DELETE RESTRICT,
        file_sha256 TEXT,
        byte_size INTEGER CHECK(byte_size IS NULL OR byte_size>=0),
        error_code TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        lifecycle_state TEXT NOT NULL DEFAULT 'active' CHECK(lifecycle_state IN ('active','trashed')),
        lifecycle_revision INTEGER NOT NULL DEFAULT 0 CHECK(lifecycle_revision>=0),
        lifecycle_updated_at TEXT,
        UNIQUE(id,owner_user_id,patient_id,task_id),
        CHECK(asset_id IS NULL OR asset_id=id),
        FOREIGN KEY(task_id,owner_user_id,patient_id)
          REFERENCES detection_tasks(id,owner_user_id,patient_id) ON DELETE RESTRICT,
        CHECK((status IN ('queued','running') AND active_slot IS NOT NULL AND active_slot=1) OR
              (status NOT IN ('queued','running') AND active_slot IS NULL)),
        CHECK((status='succeeded' AND asset_id IS NOT NULL AND file_sha256 IS NOT NULL AND byte_size IS NOT NULL) OR
              (status!='succeeded' AND asset_id IS NULL AND file_sha256 IS NULL AND byte_size IS NULL)),
        CHECK(lifecycle_state='active' OR status NOT IN ('queued','running')),
        CHECK((lifecycle_revision=0 AND lifecycle_state='active' AND lifecycle_updated_at IS NULL) OR
              (lifecycle_revision>0 AND lifecycle_updated_at IS NOT NULL))
    )""",
    "CREATE INDEX batch_reports_owner_created ON batch_report_jobs(owner_user_id,created_at DESC,id)",
    """CREATE TABLE batch_report_results (
        report_id TEXT NOT NULL,
        ordinal INTEGER NOT NULL CHECK(ordinal>=0 AND ordinal<100),
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        image_id TEXT NOT NULL,
        model_id TEXT NOT NULL,
        source TEXT NOT NULL CHECK(source IN ('raw','reviewed')),
        raw_version TEXT NOT NULL,
        revision_id TEXT,
        advice_id TEXT REFERENCES advice_jobs(id) ON DELETE RESTRICT,
        PRIMARY KEY(report_id,ordinal),
        UNIQUE(report_id,image_id,model_id),
        FOREIGN KEY(report_id,owner_user_id,patient_id,task_id)
          REFERENCES batch_report_jobs(id,owner_user_id,patient_id,task_id) ON DELETE RESTRICT,
        FOREIGN KEY(image_id,owner_user_id,patient_id,task_id)
          REFERENCES image_assets(id,owner_user_id,patient_id,task_id) ON DELETE RESTRICT,
        FOREIGN KEY(raw_version,owner_user_id,task_id,image_id,model_id)
          REFERENCES raw_results(raw_version,owner_user_id,task_id,image_id,model_id) ON DELETE RESTRICT,
        FOREIGN KEY(revision_id,raw_version)
          REFERENCES review_revisions(revision_id,raw_version) ON DELETE RESTRICT,
        CHECK((source='raw' AND revision_id IS NULL) OR (source='reviewed' AND revision_id IS NOT NULL))
    )""",
)


def migrate_batch_report_workspace(storage_dir):
    """Explicit v12 -> v13 migration; back up before the atomic DDL transaction."""
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions == list(range(1, 14)):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(BATCH_REPORT_TABLES) <= tables or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Batch report schema is incomplete")
                return MigrationResult(13, False, None)
        if versions != list(range(1, 13)):
            raise ReviewMigrationError("Batch report migration requires a contiguous v12 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_batch_report_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != list(range(1, 13)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (13,?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Batch report foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(13, True, backup)
