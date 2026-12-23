"""Case recycle state; no files or original/review contents are removed."""
from .review_store import ReviewStore, ReviewConflict, ReviewNotFound, digest, now
from .edit_lease import LeaseIdentity


class CaseRecycleUnavailable(ReviewConflict):
    pass


class CaseRecycled(ReviewConflict):
    pass


def require_case_writable(connection, owner, task, image):
    if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=10").fetchone():
        return
    if connection.execute("""SELECT 1 FROM case_lifecycle l JOIN saved_cases c ON c.case_id=l.saved_case_id
        WHERE l.state='trashed' AND l.owner_user_id=? AND c.owner_user_id=? AND c.task_id=? AND c.image_id=?""",
        (owner, owner, task, image)).fetchone():
        raise CaseRecycled("Restore the recycled case before editing")


class CaseLifecycle:
    def __init__(self, root, leases):
        self.store = ReviewStore(root)
        self.leases = leases

    @staticmethod
    def _context(connection, owner, case):
        if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=10").fetchone():
            raise CaseRecycleUnavailable("Case recycle migration required")
        row = connection.execute("SELECT * FROM saved_cases WHERE case_id=? AND owner_user_id=?", (case, owner)).fetchone()
        if row is not None:
            column = "saved_case_id"
        else:
            row = connection.execute("SELECT * FROM legacy_case_sources WHERE source_id=? AND owner_user_id=? AND published_case_id IS NULL",
                                     (case, owner)).fetchone()
            column = "source_id"
        if row is None:
            raise ReviewNotFound("Case not found")
        state = connection.execute(f"SELECT * FROM case_lifecycle WHERE {column}=? AND owner_user_id=?", (case, owner)).fetchone()
        return row, column, state

    def state(self, owner, case):
        with self.store.connection() as connection:
            _, _, state = self._context(connection, owner, case)
            return dict(case_id=case, state=state["state"] if state else "active",
                        revision=state["revision"] if state else 0, updated_at=state["updated_at"] if state else None)

    def change(self, identity, epoch, case, *, expected_revision, trashed):
        if not isinstance(identity, LeaseIdentity):
            raise PermissionError("Authenticated lease required")
        if type(expected_revision) is not int or expected_revision < 0 or type(trashed) is not bool:
            raise ValueError("Invalid recycle command")
        with self.leases.fenced_write(identity, epoch), self.store.connection(True) as connection:
            row, column, previous = self._context(connection, identity.owner_id, case)
            version = previous["revision"] if previous else 0
            if version != expected_revision:
                raise ReviewConflict("Case recycle revision changed")
            state = "trashed" if trashed else "active"
            if (previous["state"] if previous else "active") == state:
                return dict(case_id=case, state=state, revision=version, updated_at=previous["updated_at"] if previous else None)
            stamp = now()
            saved = case if column == "saved_case_id" else None
            legacy = case if column == "source_id" else None
            entry = digest(dict(owner=identity.owner_id, kind=column, case=case))
            connection.execute("""INSERT INTO case_lifecycle VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(entry_id) DO UPDATE SET state=excluded.state,revision=excluded.revision,updated_at=excluded.updated_at""",
                (entry, identity.owner_id, saved, legacy, state, version + 1, stamp))
            return dict(case_id=case, state=state, revision=version + 1, updated_at=stamp)
