from __future__ import annotations

from datetime import datetime
from html import escape
import ipaddress
from pathlib import Path
from types import SimpleNamespace

import gradio as gr

from . import settings_store
from .gradio_files import file_component_output, remember_allowed_file_root
from .ui_content import context_help_html, inline_status_html
from .workspace_backup import (
    create_workspace_backup, file_digest, inspect_workspace_backup, restore_workspace_backup,
)
from .workspace_maintenance import restart_target


def build_backup_controls() -> SimpleNamespace:
    with gr.Column(elem_classes=["settings-card", "backup-workspace"]):
        gr.HTML('<div class="backup-heading"><h3>工作区备份</h3>' + context_help_html(
            "备份与恢复", "仅包含已保存的数据，不包含未保存检测、模型权重或配置中的明文 API Key。"
            "备份文件未加密，包含病例隐私，请妥善保存并仅恢复可信文件。"
            "恢复前保留安全备份，新目录启用后必须重启应用。") + '</div>')
        create = gr.Button("创建工作区备份", elem_classes=["secondary-action", "backup-create"])
        download = gr.File(label="已创建备份", interactive=False, visible=False, elem_classes=["backup-file"])
        created_details = gr.HTML()
        with gr.Accordion("恢复工作区", open=False, elem_classes=["backup-restore", "settings-advanced"]):
            archive = gr.File(label="备份文件", file_types=[".zip"], type="filepath", elem_classes=["backup-file"])
            target = gr.Textbox(label="新恢复目录", lines=1, max_lines=1)
            validate = gr.Button("校验备份", elem_classes=["secondary-action"])
            details = gr.HTML()
            confirm = gr.Checkbox(label="确认恢复可信备份并切换工作区", interactive=False)
            restore = gr.Button("恢复到新目录", interactive=False, variant="primary")
        feedback = gr.HTML()
        validated = gr.State(None)
    return SimpleNamespace(**locals())


def _local_only(request: gr.Request | None) -> None:
    host = str(getattr(getattr(request, "client", None), "host", "") or "").split("%", 1)[0]
    try:
        local = not host or host.casefold() == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if not local:
        raise gr.Error("工作区备份和恢复仅允许本机浏览器操作。")


def _current_root(storage_dir: str) -> Path:
    root = Path(settings_store.load_settings().storage_dir).expanduser().resolve()
    if Path(storage_dir).expanduser().resolve() != root:
        raise ValueError("存储目录尚未保存或工作区已切换，请先保存设置并刷新页面。")
    return root


def _summary(details: dict) -> str:
    manifest = details["manifest"]
    local_time = datetime.fromisoformat(manifest["created_at"]).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    labels = [("备份时间", local_time),
              ("数据库版本", manifest["database_version"]), ("患者档案", manifest["counts"]["patients"]),
              ("病例记录", manifest["counts"]["cases"]), ("检测任务", manifest["counts"]["detection_tasks"]),
              ("对话记录", manifest["counts"]["conversations"])]
    return '<dl class="backup-summary">' + "".join(
        f'<div><dt>{escape(str(label))}</dt><dd>{escape(str(value))}</dd></div>' for label, value in labels) + '</dl>'


def create_workspace_backup_ui(storage_dir: str, request: gr.Request | None = None):
    _local_only(request)
    try:
        root = _current_root(storage_dir)
        path = create_workspace_backup(str(root))
        details = inspect_workspace_backup(path)
        remember_allowed_file_root(root)
        return (inline_status_html(f"备份已创建：{path.name}"), file_component_output(path), _summary(details))
    except (OSError, ValueError) as exc:
        return inline_status_html(str(exc), "warning"), gr.update(value=None, visible=False), ""


def invalidate_backup_validation():
    return None, "", gr.update(interactive=False), gr.update(value=False, interactive=False)


def validate_workspace_backup_ui(archive_path: str | None, storage_dir: str, request: gr.Request | None = None):
    _local_only(request)
    try:
        _current_root(storage_dir)
        if not archive_path:
            raise ValueError("请先选择一个备份文件。")
        details = inspect_workspace_backup(archive_path)
        state = {"path": str(Path(archive_path).resolve()), "sha256": details["sha256"],
                 "config_digest": file_digest(settings_store.CONFIG_PATH)}
        return (state, _summary(details), gr.update(interactive=True), gr.update(value=False, interactive=True),
                inline_status_html("备份完整性校验通过。"))
    except (OSError, ValueError) as exc:
        return (*invalidate_backup_validation(), inline_status_html(str(exc), "warning"))


def maintenance_notice():
    target = restart_target()
    notice = inline_status_html("恢复已完成，请关闭并重新启动应用。当前会话已停止保存和修改数据。", "warning") if target else ""
    return gr.update(value=notice, visible=bool(target))


def restore_workspace_backup_ui(archive_path: str | None, target_dir: str, confirmed: bool,
                                validated: dict | None, storage_dir: str, request: gr.Request | None = None):
    _local_only(request)
    try:
        root = _current_root(storage_dir)
        if not confirmed or not validated:
            raise ValueError("请先校验备份并勾选恢复确认。")
        if (not archive_path or str(Path(archive_path).resolve()) != validated["path"]
                or file_digest(settings_store.CONFIG_PATH) != validated["config_digest"]):
            raise ValueError("备份或当前设置已变化，请重新校验后确认恢复。")
        target = target_dir.strip() or str(root.with_name(root.name + "-restored-" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")))
        result = restore_workspace_backup(archive_path, target, str(root), expected_digest=validated["sha256"], activate=True)
        feedback = inline_status_html(f"已恢复到：{result['target_dir']}\n恢复前安全备份：{result['safety_backup']}")
        return (feedback, result["target_dir"], None, gr.update(value=False, interactive=False),
                gr.update(interactive=False), gr.update(interactive=False), gr.update(interactive=False),
                maintenance_notice(), gr.update(interactive=False))
    except (OSError, ValueError) as exc:
        return (inline_status_html(str(exc), "warning"), gr.update(), None,
                gr.update(value=False, interactive=False), gr.update(interactive=False), gr.update(), gr.update(),
                maintenance_notice(), gr.update())
