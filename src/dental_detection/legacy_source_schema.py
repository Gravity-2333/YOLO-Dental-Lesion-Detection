"""v5 preserves original legacy metadata independently of published case identities."""
from contextlib import closing
from pathlib import Path
import sqlite3
from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

SOURCE_SCHEMA_VERSION = 5
SOURCE_TABLES = ("legacy_case_sources",)
SOURCE_DDL = """CREATE TABLE legacy_case_sources (
    source_id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    published_case_id TEXT REFERENCES saved_cases(case_id) ON DELETE RESTRICT,
    content_sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    UNIQUE(owner_user_id, content_sha256),
    FOREIGN KEY(patient_id, owner_user_id) REFERENCES patients(id, owner_user_id) ON DELETE RESTRICT
)"""


def migrate_legacy_source_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions in ([1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7]):
                if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='legacy_case_sources'").fetchone() or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Legacy source schema is incomplete")
                if versions[-1] >= 6:
                    from .task_schema import TASK_TABLES
                    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if not set(TASK_TABLES) <= tables:
                        raise ReviewMigrationError("Task schema is incomplete")
                    if versions[-1] >= 7 and "report_jobs" not in tables:
                        raise ReviewMigrationError("Report schema is incomplete")
                return MigrationResult(versions[-1], False, None)
        if versions != [1, 2, 3, 4]:
            raise ReviewMigrationError("Legacy source migration requires a contiguous v4 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_legacy_source_migration")
        with closing(sqlite3.connect(database, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != [1, 2, 3, 4]:
                    raise ReviewMigrationError("Workspace version changed during migration")
                connection.execute(SOURCE_DDL)
                connection.execute("INSERT INTO schema_migrations VALUES (5, ?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Legacy source foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(5, True, backup)
