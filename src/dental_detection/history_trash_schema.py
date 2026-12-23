"""Host-only v11 -> v12 migration for recoverable history deletion."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

HISTORY_TRASH_SCHEMA_VERSION = 12
HISTORY_TRASH_TABLES = ("history_lifecycle",)
DDL = (
    """CREATE TABLE history_lifecycle (
        entry_id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        task_id TEXT UNIQUE REFERENCES detection_tasks(id) ON DELETE RESTRICT,
        legacy_key TEXT UNIQUE,
        state TEXT NOT NULL CHECK(state IN ('active','trashed')),
        revision INTEGER NOT NULL CHECK(revision > 0),
        updated_at TEXT NOT NULL,
        CHECK((task_id IS NOT NULL) != (legacy_key IS NOT NULL)),
        CHECK(legacy_key IS NULL OR (length(legacy_key)=64 AND legacy_key NOT GLOB '*[^0-9a-f]*'))
    )""",
)


def migrate_history_trash_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions == list(range(1, 13)):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(HISTORY_TRASH_TABLES) <= tables or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("History trash schema is incomplete")
                return MigrationResult(12, False, None)
        if versions != list(range(1, 12)):
            raise ReviewMigrationError("History trash migration requires a contiguous v11 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_history_trash_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != list(range(1, 12)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (12,?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("History trash foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(12, True, backup)
