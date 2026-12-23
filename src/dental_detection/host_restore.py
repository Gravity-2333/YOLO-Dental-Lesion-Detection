"""Restore a verified copy, then atomically select it for the next API launch."""
from pathlib import Path

from .api.workspace_validation import (
    CURRENT_API_WORKSPACE_VERSION, SUPPORTED_API_VERSIONS, WorkspaceUpgradeRequired, validate_api_workspace,
)
from .host_control_files import HostControlError
from .launch_workspace import LaunchWorkspace
from .workspace_backup import BackupError, inspect_workspace_backup, restore_workspace_backup, _database_details
from .workspace_maintenance import mark_restart_required


def relocate_and_activate(root, origin, owner, selected, operation_id, settings, *, require_current=False):
    """Called under the service maintenance barrier; retain source and receipts."""
    from .workspace_backup import create_workspace_backup, file_digest
    current = Path(root).resolve()
    target = Path(selected["target"]).expanduser()
    if not target.is_absolute():
        raise BackupError("请填写新数据目录的完整绝对路径。")
    target = target.resolve()
    if target.exists() or target == current or current in target.parents or target in current.parents:
        raise BackupError("请使用当前工作区之外、尚未创建的新目录；不会覆盖或合并现有目录。")
    if not target.parent.is_dir():
        raise BackupError("新数据目录的上级文件夹尚未创建。")
    if LaunchWorkspace(origin).selected() != current:
        raise HostControlError("Active launch selection no longer matches this service")
    archive = create_workspace_backup(str(current), purpose="before_relocate", settings=settings)
    restored = restore_and_activate(current, origin, owner,
        dict(archive=str(archive), target=str(target), expected_sha256=file_digest(archive)), operation_id, settings,
        require_current=require_current)
    return dict(restored, source_dir=str(current), archive=str(archive), source_retained=True)


def restore_and_activate(root, origin, owner, selected, restore_id, settings, *, require_current=False):
    # Imported at execution time: runtime assembles the host-control adapter.
    from .api.runtime import workspace_process_lock, WorkspaceInUseError
    root, origin = Path(root).resolve(), Path(origin).resolve()
    selection = LaunchWorkspace(origin)
    if selection.selected() != root:
        raise HostControlError("Active launch selection no longer matches this service")
    details = inspect_workspace_backup(selected["archive"])
    if details["sha256"] != selected["expected_sha256"]:
        raise BackupError("备份已变化，请重新校验。")
    version = details["manifest"]["database_version"]
    if require_current and version != CURRENT_API_WORKSPACE_VERSION:
        raise WorkspaceUpgradeRequired(
            f"请先将备份恢复到独立目录，并将副本升级到 v{CURRENT_API_WORKSPACE_VERSION} 后再启用。"
        )
    if version not in SUPPORTED_API_VERSIONS:
        raise BackupError("该版本需先在副本中显式迁移，不能直接启用为API工作区。")
    restored = restore_workspace_backup(selected["archive"], selected["target"], str(root),
        expected_digest=selected["expected_sha256"], activate=False, settings=settings)
    target = Path(restored["target_dir"]).resolve()
    # Keep the verified but inactive copy if activation fails. Never delete or
    # rename an operator-selected directory as part of a configuration failure.
    try:
        with workspace_process_lock(target):
            validate_api_workspace(target, owner, require_current=require_current)
            # Legacy auto_save means chat autosave, not case autosave. Only an
            # existing detection-preferences document supplies case defaults.
            verified = _database_details(target)
            state = selection.activate(root, target, owner, restored["preferences"], restore_id, selected["expected_sha256"])
            mark_restart_required(str(target))
    except WorkspaceInUseError as exc:
        raise HostControlError("Restored copy is already open; launch selection was not changed") from exc
    return dict(target_dir=str(target), safety_backup=restored["safety_backup"], counts=verified["counts"],
        restart_required=True, launch_workspace=str(origin), launch_revision=state["revision"],
        archive_sha256=selected["expected_sha256"])
