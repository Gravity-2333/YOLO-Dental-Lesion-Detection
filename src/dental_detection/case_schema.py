"""Explicit v3 -> v4 migration with a complete pre-migration backup."""
from contextlib import closing
from pathlib import Path
import sqlite3
from .case_publication import CASE_SCHEMA_VERSION, CASE_TABLES, CASE_DDL, publish_review_case
from .schemas.review import FormalResult
from .review_schema import MigrationResult, ReviewMigrationError, _versions
from .review_store import now
from .workspace_maintenance import persistence_guard


def migrate_case_workspace(storage_dir):
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace/workspace.sqlite3"
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            versions = _versions(connection)
            if versions in ([1, 2, 3, 4], [1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7]):
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(CASE_TABLES) <= tables or connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Case schema is incomplete")
                if versions[-1] >= 5 and "legacy_case_sources" not in tables:
                    raise ReviewMigrationError("Legacy source schema is incomplete")
                if versions[-1] >= 6:
                    from .task_schema import TASK_TABLES
                    if not set(TASK_TABLES) <= tables:
                        raise ReviewMigrationError("Task schema is incomplete")
                if versions[-1] >= 7 and "report_jobs" not in tables:
                    raise ReviewMigrationError("Report schema is incomplete")
                return MigrationResult(versions[-1], False, None)
        if versions != [1, 2, 3]:
            raise ReviewMigrationError("Case migration requires a contiguous v3 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_case_migration")
        with closing(sqlite3.connect(database, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                if _versions(connection) != [1, 2, 3]:
                    raise ReviewMigrationError("Workspace version changed during migration")
                for statement in CASE_DDL:
                    connection.execute(statement)
                for row in connection.execute("""SELECT r.payload_json FROM review_revisions r
                    JOIN review_drafts d ON d.base_revision_id=r.revision_id AND d.raw_version=r.raw_version""").fetchall():
                    publish_review_case(connection, FormalResult.model_validate_json(row[0]))
                connection.execute("INSERT INTO schema_migrations VALUES (?, ?)", (CASE_SCHEMA_VERSION, now()))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ReviewMigrationError("Case foreign key check failed")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return MigrationResult(CASE_SCHEMA_VERSION, True, backup)
