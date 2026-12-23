from __future__ import annotations

from types import ModuleType, SimpleNamespace


def bind_backup_events(c: SimpleNamespace, h: ModuleType) -> None:
    b = c.settings.backup
    b.create.click(fn=h.create_workspace_backup_ui, inputs=c.storage_dir,
                   outputs=[b.feedback, b.download, b.created_details],
                   concurrency_id="workspace-backup", concurrency_limit=1, show_progress="minimal")
    b.validate.click(fn=h.validate_workspace_backup_ui, inputs=[b.archive, c.storage_dir],
                     outputs=[b.validated, b.details, b.restore, b.confirm, b.feedback],
                     concurrency_id="workspace-backup", concurrency_limit=1, show_progress="minimal")
    b.restore.click(fn=h.restore_workspace_backup_ui,
                    inputs=[b.archive, b.target, b.confirm, b.validated, c.storage_dir],
                    outputs=[b.feedback, b.target, b.validated, b.confirm, b.restore, b.create, b.validate,
                             c.maintenance_banner, c.save_settings_btn],
                    concurrency_id="workspace-backup", concurrency_limit=1, show_progress="minimal")
    h.gr.on(triggers=[b.archive.change, c.storage_dir.input, c.save_settings_btn.click],
            fn=h.invalidate_backup_validation, outputs=[b.validated, b.details, b.restore, b.confirm],
            queue=False, show_progress="hidden")
    b.target.input(fn=lambda: False, outputs=b.confirm, queue=False, show_progress="hidden")
    c.demo.load(fn=h.maintenance_notice, outputs=c.maintenance_banner, show_progress="hidden")
