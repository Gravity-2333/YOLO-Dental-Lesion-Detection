"""Host-only v10-to-v11 report trash migration on a new restored workspace."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from src.dental_detection.api.runtime import workspace_process_lock
    from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup, inspect_workspace_backup
    from src.dental_detection.report_trash_schema import migrate_report_trash_workspace
    parser = argparse.ArgumentParser(description="将v10工作区备份恢复到全新目录，再升级报告回收存储v11，不修改源库或激活配置。")
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    args = parser.parse_args()
    source, target = Path(args.source).resolve(), Path(args.target).resolve()
    if not source.is_dir() or target.exists() or target.is_relative_to(source) or source.is_relative_to(target):
        parser.error("源目录须存在；目标须为源目录之外的全新目录。")
    with workspace_process_lock(source):
        archive = create_workspace_backup(str(source), purpose="before_report_trash_copy")
        if inspect_workspace_backup(archive)["manifest"]["database_version"] != 10:
            parser.error("报告回收副本迁移要求v10源工作区。")
        restore_workspace_backup(archive, target, str(source), activate=False)
        migrate_report_trash_workspace(target)
    print(target)
    print("v11 copy ready; start_api.py --workspace must explicitly select this copy")


if __name__ == "__main__":
    main()
