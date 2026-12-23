"""Host-only v7-to-v8 advice migration on a new restored workspace."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from src.dental_detection.api.runtime import workspace_process_lock
    from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup, inspect_workspace_backup
    from src.dental_detection.advice_schema import migrate_advice_workspace
    parser = argparse.ArgumentParser(description="将v7工作区备份恢复到全新目录，再升级建议运行时v8，不修改源库或激活配置。")
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    args = parser.parse_args()
    source, target = Path(args.source).resolve(), Path(args.target).resolve()
    if not source.is_dir() or target.exists() or target.is_relative_to(source) or source.is_relative_to(target):
        parser.error("源目录须存在；目标须为源目录之外的全新目录。")
    with workspace_process_lock(source):
        archive = create_workspace_backup(str(source), purpose="before_advice_copy")
        if inspect_workspace_backup(archive)["manifest"]["database_version"] != 7:
            parser.error("建议副本迁移要求v7源工作区。")
        restore_workspace_backup(archive, target, str(source), activate=False)
        migrate_advice_workspace(target)
    print(target)
    print("v8 copy ready; start_api.py --workspace must explicitly select this copy")


if __name__ == "__main__":
    main()
