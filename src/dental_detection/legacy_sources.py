"""Preserve legacy metadata without fabricating timestamps, image assets or model results."""
from .review_store import digest, canonical, now, ReviewNotFound
from .legacy_review import LegacyReviewUnavailable


def record_source(connection, owner, snapshot, published_case_id=None):
    declared_owner = snapshot.get("owner_user_id", "personal-owner")
    patient = snapshot.get("patient_id") or "personal-self"
    if declared_owner != owner or not connection.execute(
            "SELECT 1 FROM patients WHERE id=? AND owner_user_id=?", (patient, owner)).fetchone():
        raise ReviewNotFound("Legacy source patient/owner mismatch")
    if published_case_id and not connection.execute(
            "SELECT 1 FROM saved_cases WHERE case_id=? AND owner_user_id=? AND patient_id=?",
            (published_case_id, owner, patient)).fetchone():
        raise ReviewNotFound("Legacy source case mismatch")
    checksum = digest(snapshot)
    source_id = digest(dict(owner=owner, content=checksum))
    if connection.execute("SELECT 1 FROM schema_migrations WHERE version=10").fetchone():
        if connection.execute("SELECT 1 FROM case_lifecycle WHERE source_id=? AND owner_user_id=? AND state='trashed'",
                              (source_id, owner)).fetchone():
            from .case_lifecycle import CaseRecycled
            raise CaseRecycled("Restore the recycled legacy case before importing it again")
    connection.execute("""INSERT INTO legacy_case_sources VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_id) DO NOTHING""",
        (source_id, owner, patient, published_case_id, checksum, canonical(snapshot), now()))
    return source_id


def import_legacy_summary(store, owner, snapshot):
    if snapshot.get("case_format_version", 1) != 1:
        raise LegacyReviewUnavailable("Only summary-only legacy cases are accepted")
    with store.connection(True) as connection:
        store._authorize(connection, owner, "", "", 0, "import_legacy")
        return record_source(connection, owner, snapshot)
