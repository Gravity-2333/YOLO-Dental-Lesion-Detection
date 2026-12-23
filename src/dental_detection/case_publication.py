"""Publish current case revisions inside the caller's review transaction."""
from .review_store import digest, now, ReviewConflict

CASE_SCHEMA_VERSION = 4
CASE_TABLES = ("saved_cases", "case_results")
CASE_DDL = (
    "CREATE UNIQUE INDEX review_revision_context ON review_revisions(revision_id, raw_version)",
    """CREATE TABLE saved_cases (
        case_id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        image_id TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(owner_user_id, task_id, image_id),
        FOREIGN KEY(image_id, owner_user_id, patient_id, task_id)
          REFERENCES image_assets(id, owner_user_id, patient_id, task_id) ON DELETE RESTRICT
    )""",
    """CREATE TABLE case_results (
        raw_version TEXT PRIMARY KEY REFERENCES raw_results(raw_version) ON DELETE RESTRICT,
        case_id TEXT NOT NULL REFERENCES saved_cases(case_id) ON DELETE RESTRICT,
        revision_id TEXT NOT NULL,
        FOREIGN KEY(revision_id, raw_version)
          REFERENCES review_revisions(revision_id, raw_version) ON DELETE RESTRICT
    )""",
)


def publish_review_case(connection, result):
    if not connection.in_transaction:
        raise ReviewConflict("Case publication requires a review transaction")
    revision = result.revision
    row = connection.execute("SELECT * FROM raw_results WHERE raw_version=?", (revision.raw_version,)).fetchone()
    stored = connection.execute("SELECT raw_version FROM review_revisions WHERE revision_id=?",
                                (revision.revision_id,)).fetchone()
    if row is None or stored is None or stored[0] != revision.raw_version:
        raise ReviewConflict("Case publication revision context mismatch")
    from .case_lifecycle import require_case_writable
    require_case_writable(connection, row["owner_user_id"], row["task_id"], row["image_id"])
    case_id = digest(dict(owner=row["owner_user_id"], task=row["task_id"], image=row["image_id"]))
    stamp = now()
    connection.execute("""INSERT INTO saved_cases(case_id,owner_user_id,patient_id,task_id,image_id,created_at,updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(case_id) DO UPDATE SET updated_at=excluded.updated_at""",
        (case_id, row["owner_user_id"], row["patient_id"], row["task_id"], row["image_id"], stamp, stamp))
    connection.execute("""INSERT INTO case_results VALUES (?, ?, ?)
        ON CONFLICT(raw_version) DO UPDATE SET revision_id=excluded.revision_id""",
        (revision.raw_version, case_id, revision.revision_id))
    return True
