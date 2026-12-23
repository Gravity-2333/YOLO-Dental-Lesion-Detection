"""Explicit v5-to-v6 task migration; no implicit upgrade at server startup."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

TASK_SCHEMA_VERSION = 6
TASK_TABLES = ("task_controls", "task_items", "idempotency_records")
TASK_COLUMNS = ("id", "owner_user_id", "patient_id", "status", "model_name",
                "parameters_json", "result_summary_json", "error_message",
                "created_at", "started_at", "completed_at")
TASK_DDL = (
    """CREATE TABLE detection_tasks_new (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        patient_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN
            ('queued','running','succeeded','partial','failed','cancelled','interrupted')),
        model_name TEXT NOT NULL,
        parameters_json TEXT NOT NULL DEFAULT '{}',
        result_summary_json TEXT NOT NULL DEFAULT '{}',
        error_message TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
        UNIQUE(id, owner_user_id),
        FOREIGN KEY(patient_id, owner_user_id)
          REFERENCES patients(id, owner_user_id) ON DELETE RESTRICT
    )""",
    "INSERT INTO detection_tasks_new ({0}) SELECT {0} FROM detection_tasks".format(
        ",".join(TASK_COLUMNS)),
    "DROP TABLE detection_tasks",
    "ALTER TABLE detection_tasks_new RENAME TO detection_tasks",
    "CREATE INDEX detection_tasks_owner_patient_idx ON detection_tasks(owner_user_id, patient_id, created_at DESC)",
    "CREATE UNIQUE INDEX review_task_context ON detection_tasks(id, owner_user_id, patient_id)",
    """CREATE TABLE task_controls (
        task_id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        session_id TEXT NOT NULL,
        execution_snapshot_json TEXT NOT NULL,
        cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
        active_slot INTEGER UNIQUE CHECK(active_slot IS NULL OR active_slot=1),
        FOREIGN KEY(task_id, owner_user_id)
          REFERENCES detection_tasks(id, owner_user_id) ON DELETE RESTRICT
    )""",
    """CREATE TABLE task_items (
        task_id TEXT NOT NULL,
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        ordinal INTEGER NOT NULL CHECK(ordinal>=0),
        upload_id TEXT NOT NULL,
        image_id TEXT,
        status TEXT NOT NULL CHECK(status IN
            ('queued','running','succeeded','partial','failed','cancelled','interrupted')),
        persistence_status TEXT NOT NULL DEFAULT 'not_requested'
            CHECK(persistence_status IN ('not_requested','pending','saved','failed')),
        error_code TEXT NOT NULL DEFAULT '',
        result_refs_json TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY(task_id, ordinal),
        FOREIGN KEY(task_id, owner_user_id, patient_id)
          REFERENCES detection_tasks(id, owner_user_id, patient_id) ON DELETE RESTRICT,
        FOREIGN KEY(image_id, owner_user_id, patient_id, task_id)
          REFERENCES image_assets(id, owner_user_id, patient_id, task_id) ON DELETE RESTRICT
    )""",
    """CREATE TABLE idempotency_records (
        owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        session_id TEXT NOT NULL,
        action TEXT NOT NULL,
        idempotency_key TEXT NOT NULL,
        request_sha256 TEXT NOT NULL,
        response_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        PRIMARY KEY(owner_user_id, session_id, action, idempotency_key)
    )""",
)


def migrate_task_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions in (list(range(1, 7)), list(range(1, 8)), list(range(1, 9))):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(TASK_TABLES) <= tables or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Task schema is incomplete")
                if versions[-1] >= 7 and "report_jobs" not in tables:
                    raise ReviewMigrationError("Report schema is incomplete")
                if versions[-1] >= 8 and "advice_jobs" not in tables:
                    raise ReviewMigrationError("Advice schema is incomplete")
                return MigrationResult(versions[-1], False, None)
        if versions != list(range(1, 6)):
            raise ReviewMigrationError("Task migration requires a contiguous v5 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_task_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            # FK mode must be set outside the transaction. Never rename the old table:
            # that would redirect its children to the name that is later dropped.
            connection.execute("PRAGMA foreign_keys=OFF")
            try:
                connection.execute("BEGIN EXCLUSIVE")
                if _versions(connection) != list(range(1, 6)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(detection_tasks)"))
                indexes = {row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='detection_tasks' AND sql IS NOT NULL")}
                if columns != TASK_COLUMNS or indexes != {"detection_tasks_owner_patient_idx", "review_task_context"}:
                    raise ReviewMigrationError("Unexpected task schema; refusing a lossy rebuild")
                for statement in TASK_DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (6, ?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Task migration foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            finally:
                connection.execute("PRAGMA foreign_keys=ON")
        return MigrationResult(6, True, backup)
