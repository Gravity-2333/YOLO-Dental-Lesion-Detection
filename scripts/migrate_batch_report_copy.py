"""Back up a v12 workspace and migrate only a new, inactive copy to v13."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from src.dental_detection.api.runtime import workspace_process_lock
    from src.dental_detection.workspace_backup import (
        create_workspace_backup, restore_workspace_backup, inspect_workspace_backup,
    )
    from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
    parser = argparse.ArgumentParser(description="将v12工作区恢复到全新副本并升级v13，不改源库、不激活配置。")
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    args = parser.parse_args()
    source, target = Path(args.source).resolve(), Path(args.target).resolve()
    if not source.is_dir() or target.exists() or target.is_relative_to(source) or source.is_relative_to(target):
        parser.error("源目录须存在；目标须为源目录之外的全新目录。")
    with workspace_process_lock(source):
        archive = create_workspace_backup(str(source), purpose="before_batch_report_copy")
        if inspect_workspace_backup(archive)["manifest"]["database_version"] != 12:
            parser.error("批量报告副本迁移要求v12源工作区。")
        restore_workspace_backup(archive, target, str(source), activate=False)
        with workspace_process_lock(target):
            migrate_batch_report_workspace(target)
    print(target)
    print("v13 copy prepared; configuration unchanged. Select this copy explicitly with start_api.py --workspace.")


if __name__ == "__main__":
    main()
