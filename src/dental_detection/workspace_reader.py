"""Existing workspace queries without implicit initialization or migration."""
from contextlib import contextmanager
import sqlite3

from .workspace_store import WorkspaceStore, WorkspaceError
from .workspace_maintenance import persistence_guard


class WorkspaceReader(WorkspaceStore):
    def patient_page(self, owner_id: str, *, include_archived: bool, keyword: str, offset: int, limit: int):
        owner = self.get_user(owner_id)
        where = "owner_user_id = ?"
        params = [owner.id]
        if not include_archived:
            where += " AND is_archived = 0"
        term = keyword.strip().casefold()
        with self._connection() as connection:
            if term:
                connection.create_function("casefold", 1, str.casefold, deterministic=True)
                where += """ AND (instr(casefold(display_name), ?) OR instr(casefold(external_reference), ?)
                                  OR instr(casefold(id), ?))"""
                params.extend([term, term, term])
            # Return the total and rows from the same snapshot even when another process writes.
            connection.execute("BEGIN")
            total = connection.execute("SELECT COUNT(*) FROM patients WHERE " + where, params).fetchone()[0]
            if offset >= total:
                return [], total
            rows = connection.execute(
                "SELECT * FROM patients WHERE " + where + " ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
            return [self._patient_from_row(row) for row in rows], total

    def initialize(self):
        with self._connection() as connection:
            versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
            if versions not in ([1, 2], [1, 2, 3], [1, 2, 3, 4], [1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7], [1, 2, 3, 4, 5, 6, 7, 8], [1, 2, 3, 4, 5, 6, 7, 8, 9], list(range(1, 11)), list(range(1, 12)), list(range(1, 13)), list(range(1, 14))):
                raise WorkspaceError("工作区需要由主机完成版本检查。")
        return self.database_path

    @contextmanager
    def _connection(self):
        with persistence_guard(), self._unlocked_connection() as connection:
            yield connection

    @contextmanager
    def _unlocked_connection(self):
        # mode=ro refuses missing databases and all SQL writes, including calls
        # inherited from the writer. Do not mkdir, initialize or change WAL mode.
        uri = self.database_path.resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()
