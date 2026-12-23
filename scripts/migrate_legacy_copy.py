"""Host command: migrate a new copy and leave configuration unchanged."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from src.dental_detection.legacy_migration import migrate_legacy_copy
    parser = argparse.ArgumentParser(description="在新目录恢复并导入旧病例，不激活或升级源目录。")
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--owner", required=True)
    args = parser.parse_args()
    path, report = migrate_legacy_copy(args.source, args.target, args.owner)
    print(path)
    print(report["status"])
    return 1 if report["status"] == "completed_with_failures" else 0


if __name__ == "__main__":
    raise SystemExit(main())
