"""v8 binds generated advice and report advice references to immutable results."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

ADVICE_SCHEMA_VERSION = 8
ADVICE_TABLES = ("advice_jobs",)
ADVICE_DDL = (
    """CREATE TABLE advice_jobs (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        image_id TEXT NOT NULL,
        model_id TEXT NOT NULL,
        source TEXT NOT NULL CHECK(source IN ('raw','reviewed')),
        raw_version TEXT NOT NULL,
        revision_id TEXT,
        requested_mode TEXT NOT NULL CHECK(requested_mode IN ('local','ai')),
        status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed','interrupted')),
        snapshot_json TEXT NOT NULL,
        snapshot_sha256 TEXT NOT NULL,
        options_json TEXT NOT NULL,
        active_slot INTEGER UNIQUE CHECK(active_slot IS NULL OR active_slot=1),
        provider TEXT CHECK(provider IS NULL OR provider IN ('local','ai')),
        text TEXT NOT NULL DEFAULT '',
        warning_code TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        CHECK(status!='succeeded' OR (provider IS NOT NULL AND length(text)>0)),
        CHECK(status='succeeded' OR provider IS NULL),
        CHECK((status IN ('queued','running') AND active_slot IS NOT NULL AND active_slot=1) OR
              (status NOT IN ('queued','running') AND active_slot IS NULL)),
        CHECK((source='raw' AND revision_id IS NULL) OR (source='reviewed' AND revision_id IS NOT NULL)),
        FOREIGN KEY(image_id,owner_user_id,patient_id,task_id)
          REFERENCES image_assets(id,owner_user_id,patient_id,task_id) ON DELETE RESTRICT,
        FOREIGN KEY(raw_version,owner_user_id,task_id,image_id,model_id)
          REFERENCES raw_results(raw_version,owner_user_id,task_id,image_id,model_id) ON DELETE RESTRICT,
        FOREIGN KEY(revision_id,raw_version)
          REFERENCES review_revisions(revision_id,raw_version) ON DELETE RESTRICT
    )""",
    "CREATE INDEX advice_jobs_owner_created ON advice_jobs(owner_user_id,created_at DESC,id)",
    "ALTER TABLE report_jobs ADD COLUMN advice_id TEXT REFERENCES advice_jobs(id) ON DELETE RESTRICT",
)


def migrate_advice_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions == list(range(1, 9)):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                columns = {row[1] for row in connection.execute("PRAGMA table_info(report_jobs)")}
                if not set(ADVICE_TABLES) <= tables or "advice_id" not in columns or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Advice schema is incomplete")
                return MigrationResult(8, False, None)
        if versions != list(range(1, 8)):
            raise ReviewMigrationError("Advice migration requires a contiguous v7 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_advice_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != list(range(1, 8)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in ADVICE_DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (8,?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Advice foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(8, True, backup)
