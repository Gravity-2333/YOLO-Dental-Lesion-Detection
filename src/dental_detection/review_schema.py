"""Explicit host migration for the API review store; legacy writers stay at v2."""
from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from .workspace_maintenance import persistence_guard

REVIEW_SCHEMA_VERSION = 3

DDL = (
    "CREATE UNIQUE INDEX review_task_context ON detection_tasks(id, owner_user_id, patient_id)",
    "CREATE UNIQUE INDEX review_image_context ON image_assets(id, owner_user_id, patient_id, task_id)",
    """CREATE TABLE raw_results (
        raw_version TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        image_id TEXT NOT NULL,
        model_id TEXT NOT NULL,
        content_sha256 TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(task_id, image_id, model_id),
        FOREIGN KEY(task_id, owner_user_id, patient_id)
          REFERENCES detection_tasks(id, owner_user_id, patient_id) ON DELETE RESTRICT,
        FOREIGN KEY(image_id, owner_user_id, patient_id, task_id)
          REFERENCES image_assets(id, owner_user_id, patient_id, task_id) ON DELETE RESTRICT
    )""",
    """CREATE TABLE review_revisions (
        revision_id TEXT PRIMARY KEY,
        raw_version TEXT NOT NULL REFERENCES raw_results(raw_version) ON DELETE RESTRICT,
        parent_revision_id TEXT REFERENCES review_revisions(revision_id) ON DELETE RESTRICT,
        content_sha256 TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        source TEXT NOT NULL CHECK(source IN ('user', 'legacy')),
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX review_revision_history ON review_revisions(raw_version, created_at, revision_id)",
    """CREATE TABLE review_drafts (
        raw_version TEXT PRIMARY KEY REFERENCES raw_results(raw_version) ON DELETE RESTRICT,
        draft_revision INTEGER NOT NULL CHECK(draft_revision >= 0),
        base_revision_id TEXT REFERENCES review_revisions(revision_id) ON DELETE RESTRICT,
        payload_json TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('active', 'submitted', 'trashed')),
        updated_at TEXT NOT NULL
    )""",
)


class ReviewMigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class MigrationResult:
    version: int
    migrated: bool
    backup: Path | None


def _versions(connection):
    return [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]


def _apply_schema(connection):
    for statement in DDL:
        connection.execute(statement)


def migrate_review_workspace(storage_dir: str | Path) -> MigrationResult:
    """Migrate only an existing v2 host-selected workspace, never from an HTTP request."""
    root = Path(storage_dir).expanduser().resolve()
    database = root / "workspace" / "workspace.sqlite3"
    if not database.is_file():
        raise ReviewMigrationError("Existing workspace database required")
    with persistence_guard(write=True):
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as check:
            versions = _versions(check)
            if versions in ([1, 2, 3], [1, 2, 3, 4], [1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7]):
                tables = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {"raw_results", "review_drafts", "review_revisions"} <= tables:
                    raise ReviewMigrationError("Review schema is incomplete")
                if check.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ReviewMigrationError("Workspace foreign key check failed")
                if versions[-1] >= 4:
                    from .case_publication import CASE_TABLES
                    if not set(CASE_TABLES) <= tables:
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
        if versions != [1, 2]:
            raise ReviewMigrationError("Migration requires a contiguous v2 workspace")
        from .workspace_backup import create_workspace_backup
        backup = create_workspace_backup(str(root), purpose="before_review_migration")
        connection = sqlite3.connect(database, timeout=10)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE")
            if _versions(connection) != [1, 2]:
                raise ReviewMigrationError("Workspace version changed during migration")
            _apply_schema(connection)
            connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                               (REVIEW_SCHEMA_VERSION, datetime.now(timezone.utc).isoformat()))
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ReviewMigrationError("Workspace foreign key check failed")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        return MigrationResult(REVIEW_SCHEMA_VERSION, True, backup)
