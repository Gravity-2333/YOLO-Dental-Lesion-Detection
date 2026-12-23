"""Read-only installation/build checks; does not authorize starting a workspace."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def format_text(result):
    labels = {'python': 'Python版本', 'frontend-files': '前端发布文件',
        'frontend-mode': '前端构建模式', 'api-import': '后端导入与契约',
        'frontend-api-contract': '前后端契约一致性', 'workspace': '工作区',
        'port': '端口', 'models': '模型文件与身份', 'CPU model execution': 'CPU实际推理',
        'transport': '传输与来源配置', 'tls': '证书链/有效期/SAN/密钥权限',
        'LAN reachability and device trust': '局域网连通、防火墙和设备信任',
        'CUDA execution': 'CUDA实际推理', 'LAN/TLS': '局域网与TLS',
        'host-control permissions': '完整主机控制权限', 'clean Windows installation': '干净Windows安装',
        'writer-lock reservation and startup race': '写锁预约与启动竞争'}

    def safe(value):
        # Escape control characters in paths/names rather than emitting terminal control sequences.
        text = str(value)
        return ''.join(character if character.isprintable() else f'\\u{ord(character):04x}' for character in text)

    summary = '所选检查通过' if result['passed'] else '未通过'
    if result['passed'] and any(check.get('warning') for check in result.get('checks', [])):
        summary = '必需检查通过，模型检查有提示'
    lines = ['预检结果：' + summary, '范围：' + safe(result['scope'])]
    for check in result.get('checks', []):
        name = check['name']
        label = '依赖 ' + name[8:] if name.startswith('package:') else labels.get(name, name)
        status = ' [通过] ' if check['passed'] else ' [失败] '
        if check.get('warning'):
            status = ' [提示] '
        lines.append(status + safe(label))
        detail = check['detail']
        if isinstance(detail, dict):
            for key, value in detail.items():
                lines.append('   ' + safe(key) + ': ' + safe(json.dumps(value, ensure_ascii=False)))
        else:
            lines.append('   ' + safe(detail))
        if check.get('warning'):
            lines.append('   已保存病例仍可打开。新检测需要所选模型可用。')
    if result.get('error'):
        lines.append(' [失败] ' + safe(result['error']) + '：' + safe(result.get('detail', '')))
    if result.get('not_checked'):
        lines.append('未检查（不包含在通过结论中）：')
        lines.extend(' - ' + safe(labels.get(name, name)) for name in result['not_checked'])
    lines.append(safe(result.get('meaning', '预检未完成，不是启动许可。')))
    return '\n'.join(lines)


def inspect_installation(frontend_dist):
    checks = []

    def record(name, passed, detail):
        checks.append(dict(name=name, passed=passed, detail=detail))

    record('python', sys.version_info >= (3, 10), sys.version.split()[0])
    required = ('fastapi', 'uvicorn', 'pydantic', 'argon2-cffi', 'python-multipart',
                'ultralytics', 'torch', 'torchvision', 'numpy', 'pillow', 'pandas',
                'pyyaml', 'opencv-python', 'openai', 'python-docx', 'gradio')
    for package in required:
        try:
            record('package:' + package, True, version(package))
        except PackageNotFoundError:
            record('package:' + package, False, '未安装；请按部署依赖文件准备环境。')
    if all(check['passed'] for check in checks):
        # Keep library cache/config defaults away from the user's home. No app lifespan runs.
        with TemporaryDirectory(prefix='dental-preflight-') as temporary:
            home = Path(temporary)
            environment = dict(HOME=temporary, USERPROFILE=temporary,
                YOLO_CONFIG_DIR=str(home / 'ultralytics'), MPLCONFIGDIR=str(home / 'matplotlib'),
                GRADIO_TEMP_DIR=str(home / 'gradio'), GRADIO_ANALYTICS_ENABLED='False')
            for name in ('ultralytics', 'matplotlib', 'gradio'):
                (home / name).mkdir()
            with patch.dict(os.environ, environment), patch.object(Path, 'home', return_value=home), redirect_stdout(sys.stderr):
                try:
                    from src.dental_detection.api.frontend import load_frontend
                    build = load_frontend(frontend_dist)
                    record('frontend-files', True, f'{build.build_id}; {len(build.files)} files')
                    record('frontend-mode', build.mode == 'application', build.mode)
                except Exception as exc:
                    record('frontend-files', False, type(exc).__name__ + '；构建缺失、损坏或路径不安全，请重新构建application。')
                    build = None
                try:
                    from src.dental_detection.api.app import create_app
                    from src.dental_detection.api.schema_identity import schema_bytes
                    digest = sha256(schema_bytes(create_app().openapi())).hexdigest()
                    record('api-import', True, digest)
                    if build is not None:
                        record('frontend-api-contract', build.schema_sha256 == digest,
                               '前端与当前后端契约一致。' if build.schema_sha256 == digest else '契约不一致；重新导出API并生成类型、构建前端。')
                except Exception as exc:
                    record('api-import', False, type(exc).__name__ + '；当前API导入或契约生成失败。')
    return dict(scope='installation-and-frontend', passed=all(item['passed'] for item in checks),
                checks=checks, not_checked=['workspace', 'models', 'port', 'CUDA execution',
                    'CPU model execution', 'tls', 'LAN reachability and device trust',
                    'host-control permissions', 'clean Windows installation'],
                meaning='此结果不是完整启动许可；未启动服务、加载权重或读取病例。依赖版本仅报告，不证明二进制兼容。')


def main():
    parser = argparse.ArgumentParser(description='新版安装与前端构建只读预检（部分门禁）')
    parser.add_argument('--format', choices=('json', 'text'), default='json', help='输出格式；默认json兼容现有采集脚本')
    parser.add_argument('--frontend-dist', type=Path, default=ROOT / 'frontend/dist')
    parser.add_argument('--workspace', type=Path, help='可选：原启动工作区锚点，按私有选择核查实际工作区')
    parser.add_argument('--require-current-workspace', action='store_true', help='要求当前工作区版本，需要--workspace')
    parser.add_argument('--password-file', type=Path, help='可选：工作区归属核查使用的密码配置；不输出密码摘要')
    parser.add_argument('--host', default='127.0.0.1')
    network = parser.add_mutually_exclusive_group()
    network.add_argument('--lan-http', action='store_true', help='显式局域网HTTP，无需证书；须指定允许来源网段')
    network.add_argument('--lan-https', action='store_true', help='检查显式HTTPS配置，须提供工作区、端口、证书及来源网段')
    parser.add_argument('--allow-client', action='append', default=[])
    parser.add_argument('--tls-cert', type=Path)
    parser.add_argument('--tls-key', type=Path)
    parser.add_argument('--tls-ca', type=Path)
    parser.add_argument('--port', type=int, help='可选：短暂绑定检查；不监听或保留端口')
    parser.add_argument('--models', nargs='?', const='required', choices=('required', 'warn'),
        help='核对登记模型摘要和运行库身份，需要--workspace。默认要求全部可用，warn 仅提示模型问题。')
    args = parser.parse_args()
    if args.password_file is not None and args.workspace is None:
        parser.error('--password-file requires --workspace')
    if args.models and args.workspace is None:
        parser.error('--models requires --workspace')
    if args.require_current_workspace and args.workspace is None:
        parser.error('--require-current-workspace requires --workspace')
    if args.lan_https:
        if not all((args.workspace, args.port, args.tls_cert, args.tls_key, args.tls_ca, args.allow_client)):
            parser.error('HTTPS preflight requires workspace, port, certificate/key/CA and allowed sources')
    elif args.lan_http:
        if not args.allow_client or any((args.tls_cert, args.tls_key, args.tls_ca)):
            parser.error('LAN HTTP requires allowed sources and does not accept TLS arguments')
        if args.workspace is None or args.port is None:
            parser.error('LAN HTTP preflight requires workspace and port')
    elif any((args.tls_cert, args.tls_key, args.tls_ca, args.allow_client)):
        parser.error('TLS and source-network arguments require --lan-https')
    transport = 'lan-https' if args.lan_https else 'lan-http' if args.lan_http else 'loopback-http'
    allowed_clients = tuple(args.allow_client)
    sys.path.insert(0, str(ROOT))
    try:
        result = inspect_installation(args.frontend_dist)
        if result['passed']:
            from preflight_host import inspect_workspace, inspect_port, inspect_models, inspect_transport, inspect_tls
            from src.dental_detection.api.workspace_validation import WorkspaceUpgradeRequired
            for name, requested, inspect in (
                ('transport', args.workspace is not None or args.port is not None or args.host != '127.0.0.1',
                 lambda: inspect_transport(args.host, args.port if args.port is not None else 7860,
                                           transport=transport, allowed_clients=allowed_clients)),
                ('workspace', args.workspace is not None, lambda: inspect_workspace(
                    args.workspace, args.password_file, require_current=args.require_current_workspace)),
                ('tls', args.lan_https, lambda: inspect_tls(args.workspace, args.password_file,
                    args.tls_cert, args.tls_key, args.tls_ca, args.host, args.port, allowed_clients)),
                ('port', args.port is not None, lambda: inspect_port(args.host, args.port,
                    transport=transport, allowed_clients=allowed_clients)),
                ('models', args.models, lambda: inspect_models(args.workspace, args.password_file)),
            ):
                if not requested:
                    continue
                try:
                    checked = inspect()
                    if name in result['not_checked']:
                        result['not_checked'].remove(name)
                except WorkspaceUpgradeRequired as exc:
                    result['checks'].append(dict(name=name, passed=False, detail=str(exc)))
                    result['passed'] = False
                    break
                except Exception as exc:
                    checked = dict(name=name, passed=False,
                        detail=type(exc).__name__ + '；核查失败，请核对配置、权限和占用情况；未修改或修复。')
                result['checks'].append(checked)
                if not checked['passed']:
                    if name == 'models' and args.models == 'warn':
                        checked['warning'] = True
                    else:
                        result['passed'] = False
                    if name == 'transport':
                        break  # Invalid listener/source configuration cannot authorize later host probes.
            if args.workspace is not None or args.port is not None:
                result['scope'] = 'installation-frontend-and-requested-host-checks'
                result['not_checked'].append('writer-lock reservation and startup race')
                result['meaning'] = '局部预检，不是启动许可；只读核查、可选内存TLS验证和端口短暂绑定，无迁移、修复、系统信任安装或服务启动；启动时仍重新验证。'
    except OSError as exc:
        result = dict(scope='installation-and-frontend', passed=False,
                      error=type(exc).__name__, detail='预检临时目录或文件访问失败。')
    print(format_text(result) if args.format == 'text' else json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
