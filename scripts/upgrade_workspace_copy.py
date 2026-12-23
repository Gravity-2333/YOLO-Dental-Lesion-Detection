"""Explicit offline v2-v12 to v13 copy upgrade; never activate or replace the source."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description='停止所有源工作区写入方后，迁移全新副本至v13；不激活、不修改源schema。')
    parser.add_argument('--source', required=True)
    parser.add_argument('--target', required=True)
    parser.add_argument('--owner', required=True, help='源库已有活跃owner；不生成或替换身份')
    args = parser.parse_args()
    from src.dental_detection.workspace_backup import BackupSpaceError, RestoreTargetOccupiedError, is_workspace_disk_full
    from src.dental_detection.workspace_upgrade import upgrade_workspace_copy
    try:
        result = upgrade_workspace_copy(args.source, args.target, args.owner)
    except Exception as exc:
        message = '迁移未完成；保留源库、备份及可能存在的目标现场，不启动该目标。'
        if isinstance(exc, BackupSpaceError) or is_workspace_disk_full(exc):
            message += '磁盘空间不足，请释放空间后选择新的目标目录重试。'
        elif isinstance(exc, RestoreTargetOccupiedError):
            message += '目标目录已被占用，请选择新的目标目录。'
        print(json.dumps(dict(status='failed', error_type=type(exc).__name__, message=message), ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'completed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
