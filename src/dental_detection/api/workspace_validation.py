"""Shared read-only readiness checks for startup and restored-workspace activation."""
import json
from pathlib import Path
import stat

from ..review_store import ReviewStore
SUPPORTED_API_VERSIONS = tuple(range(5, 14))
CURRENT_API_WORKSPACE_VERSION = SUPPORTED_API_VERSIONS[-1]


class WorkspaceUpgradeRequired(ValueError):
    pass


def validate_api_workspace(root, owner, *, require_current=False):
    report = Path(root) / 'workspace-upgrade-report.json'
    try:
        info = report.lstat()
    except FileNotFoundError:
        pass  # Workspaces created directly or before the offline upgrader have no report.
    else:
        if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('Workspace upgrade report must be a regular file')
        try:
            with report.open('rb') as stream:
                content = stream.read(64 * 1024 + 1)
            if len(content) > 64 * 1024:
                raise ValueError('Workspace upgrade report is too large')
            receipt = json.loads(content)
        except (OSError, ValueError) as exc:
            raise ValueError('Workspace upgrade report could not be verified') from exc
        if not isinstance(receipt, dict) or receipt.get('status') != 'completed':
            raise ValueError('Workspace copy upgrade did not complete; keep it offline')
    versions = validate_workspace_schema(root, owner)
    if require_current and versions[-1] != CURRENT_API_WORKSPACE_VERSION:
        raise WorkspaceUpgradeRequired(
            f"候选入口要求 v{CURRENT_API_WORKSPACE_VERSION} 工作区。请先离线升级副本，再启动。"
        )
    return versions


def validate_workspace_schema(root, owner):
    """Validate the database before the offline upgrader publishes completion."""
    with ReviewStore(root).connection() as connection:
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
        if versions not in tuple(list(range(1, version + 1)) for version in SUPPORTED_API_VERSIONS):
            raise ValueError("Host must explicitly migrate a workspace copy before API startup")
        user = connection.execute("SELECT role,is_active FROM users WHERE id=?", (owner,)).fetchone()
        if user is None or user["role"] != "owner" or not user["is_active"]:
            raise ValueError("Password owner does not match an active workspace owner")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Workspace references are invalid")
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = []
        if versions[-1] >= 9:
            from ..draft_trash_schema import DRAFT_TRASH_TABLES
            required.extend(DRAFT_TRASH_TABLES)
        for version, table in ((10, "case_lifecycle"), (11, "report_lifecycle"), (12, "history_lifecycle")):
            if versions[-1] >= version:
                required.append(table)
        if versions[-1] >= 13:
            from ..batch_report_schema import BATCH_REPORT_TABLES
            required.extend(BATCH_REPORT_TABLES)
        if not set(required) <= tables:
            raise ValueError("Workspace capability schema is incomplete")
        return versions
