"""Host-only v10 -> v11 migration for recoverable report deletion."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

REPORT_TRASH_SCHEMA_VERSION = 11
REPORT_TRASH_TABLES = ("report_lifecycle",)
DDL = (
    """CREATE TABLE report_lifecycle (
        entry_id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        job_id TEXT UNIQUE REFERENCES report_jobs(id) ON DELETE RESTRICT,
        legacy_asset_id TEXT UNIQUE REFERENCES report_assets(id) ON DELETE RESTRICT,
        state TEXT NOT NULL CHECK(state IN ('active','trashed')),
        revision INTEGER NOT NULL CHECK(revision > 0),
        updated_at TEXT NOT NULL,
        CHECK((job_id IS NOT NULL) != (legacy_asset_id IS NOT NULL))
    )""",
)


def migrate_report_trash_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions == list(range(1, 12)):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(REPORT_TRASH_TABLES) <= tables or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Report trash schema is incomplete")
                return MigrationResult(11, False, None)
        if versions != list(range(1, 11)):
            raise ReviewMigrationError("Report trash migration requires a contiguous v10 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_report_trash_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != list(range(1, 11)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (11,?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Report trash foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(11, True, backup)
