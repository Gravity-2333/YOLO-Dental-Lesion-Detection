"""Change the running host's password; secrets never enter argv or stdout."""
import argparse
import getpass
import json
from pathlib import Path
import sys
import warnings
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from src.dental_detection.host_control_client import endpoint, submit
    from src.dental_detection.host_password import protect_change
    parser = argparse.ArgumentParser(description='主机隐藏输入改密；成功后所有设备重新登录。')
    parser.add_argument('--workspace', required=True, help='正在运行的实际工作区目录')
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.exit(2, '请在主机交互式终端运行，不接受管道密码。\n')
    try:
        run_id = endpoint(args.workspace)['run_id']
        request_id = uuid4().hex
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            current = getpass.getpass('当前访问密码：')
            replacement = getpass.getpass('新访问密码（至少12字符）：')
            if replacement != getpass.getpass('再次输入新密码：'):
                raise ValueError('Password confirmation differs')
        operation = protect_change(current, replacement, run_id, request_id)
        del current, replacement
        print(f'run_id={run_id}; request_id={request_id}; 超时请用 host_maintenance.py result 查询，不要自动再次改密。', file=sys.stderr, flush=True)
        response = submit(args.workspace, operation, request_id=request_id, expected_run_id=run_id)
    except (OSError, ValueError, TimeoutError, EOFError, getpass.GetPassWarning):
        print('改密未确认完成；核对终端、密码及服务状态，已提交时先查询原回执。', file=sys.stderr)
        return 2
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0 if response['status'] == 'succeeded' else 1


if __name__ == '__main__':
    raise SystemExit(main())
