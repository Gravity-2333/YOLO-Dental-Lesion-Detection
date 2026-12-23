"""Explicit new-workspace creation; never upgrades or activates an existing directory."""
from pathlib import Path
import stat


def initialize_workspace(target, passwords):
    from .workspace_store import WorkspaceStore
    from .launch_workspace import LaunchWorkspace
    from .review_schema import migrate_review_workspace
    from .case_schema import migrate_case_workspace
    from .legacy_source_schema import migrate_legacy_source_workspace
    from .task_schema import migrate_task_workspace
    from .report_schema import migrate_report_workspace
    from .advice_schema import migrate_advice_workspace
    from .draft_trash_schema import migrate_draft_trash_workspace
    from .case_trash_schema import migrate_case_trash_workspace
    from .report_trash_schema import migrate_report_trash_workspace
    from .history_trash_schema import migrate_history_trash_workspace
    from .batch_report_schema import migrate_batch_report_workspace
    from .api.workspace_validation import validate_api_workspace

    supplied = Path(target).expanduser()
    if not supplied.is_absolute() or '..' in supplied.parts:
        raise ValueError('Use an absolute new workspace path')
    if not supplied.parent.is_dir():
        raise ValueError('Workspace parent directory must already exist')
    for part in supplied.parents:
        details = part.lstat()
        if part.is_symlink() or getattr(details, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            raise ValueError('Linked workspace parent is not supported')
    try:
        supplied.lstat()
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError('Workspace target must not exist, even if empty')
    owner = passwords.owner_id  # Validate existing host credentials before creating anything.
    root = supplied.resolve()
    if LaunchWorkspace(root).read(create_control=False) is not None:
        raise ValueError('This path already has a host launch selection; choose a new path')
    root.mkdir()  # Exclusive creation; never merge, remove, or overwrite a competing directory.
    store = WorkspaceStore(root)
    store.create_user('owner', '本机使用者', user_id=owner)
    for migrate in (migrate_review_workspace, migrate_case_workspace, migrate_legacy_source_workspace,
                    migrate_task_workspace, migrate_report_workspace, migrate_advice_workspace,
                    migrate_draft_trash_workspace, migrate_case_trash_workspace,
                    migrate_report_trash_workspace, migrate_history_trash_workspace, migrate_batch_report_workspace):
        migrate(root)
    versions = validate_api_workspace(root, owner)
    return dict(workspace=str(root), owner_id=owner, database_version=versions[-1],
                activated=False, message='空白工作区已创建；未启动或激活，请先预检，再显式指定此目录启动。')
