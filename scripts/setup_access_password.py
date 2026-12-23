"""Initialize a host password interactively; never accept a password argument."""
import argparse
import getpass
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from src.dental_detection.password_store import PasswordStore
    parser = argparse.ArgumentParser(description="首次设置主机访问密码，不覆盖已有配置。")
    parser.add_argument("--owner", help="已有工作区的owner；首次空白安装可省略并生成新身份")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("请在主机交互式终端运行；不接受管道密码。")
    store = PasswordStore()
    if store.path.exists():
        raise SystemExit("访问密码已配置；此初始化工具不会覆盖。")
    password = getpass.getpass("设置访问密码（至少12字符）：")
    if password != getpass.getpass("再次输入访问密码："):
        raise SystemExit("两次密码不一致。")
    owner = args.owner or uuid4().hex
    store.initialize(owner, password)
    print(f"访问密码已设置。owner={owner}")


if __name__ == "__main__":
    main()
