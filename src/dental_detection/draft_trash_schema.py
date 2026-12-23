"""Host-only v8 -> v9 migration for the latest discarded draft per raw result."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard

DRAFT_TRASH_SCHEMA_VERSION = 9
DRAFT_TRASH_TABLES = ("review_draft_trash", "review_draft_recoveries")
DDL = (
    """CREATE TABLE review_draft_trash (
        raw_version TEXT PRIMARY KEY REFERENCES raw_results(raw_version) ON DELETE RESTRICT,
        snapshot_id TEXT NOT NULL UNIQUE,
        draft_revision INTEGER NOT NULL CHECK(draft_revision >= 0),
        base_revision_id TEXT,
        payload_json TEXT NOT NULL,
        discarded_at TEXT NOT NULL,
        FOREIGN KEY(base_revision_id,raw_version)
          REFERENCES review_revisions(revision_id,raw_version) ON DELETE RESTRICT
    )""",
    """CREATE TABLE review_draft_recoveries (
        raw_version TEXT PRIMARY KEY REFERENCES raw_results(raw_version) ON DELETE RESTRICT,
        snapshot_id TEXT NOT NULL,
        source_draft_revision INTEGER NOT NULL CHECK(source_draft_revision >= 0),
        source_base_revision_id TEXT,
        restored_at TEXT NOT NULL,
        FOREIGN KEY(source_base_revision_id,raw_version)
          REFERENCES review_revisions(revision_id,raw_version) ON DELETE RESTRICT
    )""",
)


def migrate_draft_trash_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions == list(range(1, 10)):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(DRAFT_TRASH_TABLES) <= tables or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Draft trash schema is incomplete")
                return MigrationResult(9, False, None)
        if versions != list(range(1, 9)):
            raise ReviewMigrationError("Draft trash migration requires a contiguous v8 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_draft_trash_migration")
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=10)) as connection:
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != list(range(1, 9)):
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in DDL:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_migrations VALUES (9,?)", (now(),))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Draft trash foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(9, True, backup)
