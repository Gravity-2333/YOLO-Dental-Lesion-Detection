"""Read-only TLS certificate/key preflight; never listen, issue or install trust."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description='离线核对服务器证书、私钥和指定CA；不打开端口或安装系统信任。')
    parser.add_argument('--cert', required=True)
    parser.add_argument('--key', required=True)
    parser.add_argument('--ca', required=True, help='公开CA证书，不能传CA私钥')
    parser.add_argument('--host', required=True, help='证书必须包含的实际IP')
    args = parser.parse_args()
    from src.dental_detection.tls_preflight import inspect_tls_certificate
    try:
        _, result = inspect_tls_certificate(args.cert, args.key, args.ca, args.host)
    except (OSError, ValueError) as exc:
        result = dict(passed=False, error_type=type(exc).__name__,
                      message='证书检查失败；核对文件、证书链、有效期、SAN和私钥匹配。未启用LAN。')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
