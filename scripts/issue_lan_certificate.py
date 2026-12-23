"""Host-only issuance to new directories; no CA trust installation."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description='固定mkcert版本/摘要，显式签发全新服务器目录；不安装根信任。')
    parser.add_argument('--mkcert', required=True)
    parser.add_argument('--expected-sha256', required=True, help='已核对来源的工具SHA256；不是从待执行文件自动接受')
    parser.add_argument('--ca-directory', required=True)
    parser.add_argument('--new-ca', action='store_true', help='显式创建不存在的新CA目录；不覆盖旧CA')
    parser.add_argument('--target', required=True, help='不存在的新服务器证书目录')
    parser.add_argument('--host', required=True)
    parser.add_argument('--workspace', required=True, help='现有工作区锚点，用于排除秘密进入原/恢复数据目录')
    args = parser.parse_args()
    from src.dental_detection.certificate_issuance import issue_certificate
    try:
        result = issue_certificate(args.mkcert, args.expected_sha256, args.ca_directory, args.target,
                                   args.host, args.workspace, new_ca=args.new_ca)
    except Exception as exc:
        print(json.dumps(dict(status='failed', error_type=type(exc).__name__,
                              message='签发未完成；保留可能存在的CA/目标现场，不安装或启用，请核对配置和权限。'), ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
