"""Create one new empty API workspace for the already configured host owner."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description='为已配置访问密码的主机创建空白v13工作区；目标必须不存在，不迁移旧库。')
    parser.add_argument('--target', required=True, help='父目录已存在的全新绝对路径')
    args = parser.parse_args()
    from src.dental_detection.password_store import PasswordStore
    from src.dental_detection.workspace_initialization import initialize_workspace
    try:
        result = initialize_workspace(args.target, PasswordStore())
    except Exception as exc:
        print(json.dumps(dict(status='failed', code=type(exc).__name__,
            message='初始化失败；请核对密码配置、目录和权限。若目标已生成则保留供核查，不自动删除、不直接启动。'),
            ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(dict(status='succeeded', **result), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
