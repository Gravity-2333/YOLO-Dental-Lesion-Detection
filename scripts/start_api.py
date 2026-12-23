"""Explicit local HTTP or private-address HTTPS launcher; never starts Gradio."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    network = parser.add_mutually_exclusive_group()
    network.add_argument('--lan-http', action='store_true', help='显式局域网HTTP，无需证书；须指定允许来源网段')
    network.add_argument('--lan-https', action='store_true', help='显式TLS模式，须提供证书及允许来源网段；不自动修改防火墙')
    parser.add_argument('--allow-client', action='append', default=[], help='允许来源CIDR，可重复；须包含主机自身地址')
    parser.add_argument('--tls-cert')
    parser.add_argument('--tls-key')
    parser.add_argument('--tls-ca', help='公开根CA证书，非CA私钥')
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--workspace", required=True, help="原启动工作区锚点；恢复后按私有配置选择新目录，不自动升级数据库")
    parser.add_argument('--require-current-workspace', action='store_true', help='启动与恢复选择均要求当前工作区版本')
    parser.add_argument("--frontend-dist", default=str(ROOT / "frontend/dist"), help="本机Vue构建目录；不提供任意工作区文件")
    parser.add_argument("--api-only", action="store_true", help="显式API-only开发模式，不提供网页或构建门禁")
    parser.add_argument("--disable-host-control", action="store_true", help="显式关闭当前Windows用户专用的主机维护文件通道")
    args = parser.parse_args()
    if args.lan_https:
        if not all((args.tls_cert, args.tls_key, args.tls_ca, args.allow_client)) or args.api_only:
            parser.error('HTTPS requires certificate/key/CA, allowed source networks and an application frontend')
    elif args.lan_http:
        if not args.allow_client or any((args.tls_cert, args.tls_key, args.tls_ca)):
            parser.error('LAN HTTP requires allowed sources and does not accept TLS arguments')
        if args.api_only:
            parser.error('LAN HTTP requires an application frontend')
    elif any((args.tls_cert, args.tls_key, args.tls_ca, args.allow_client)):
        parser.error('TLS and source-network arguments require --lan-https')
    origin = Path(args.workspace).expanduser().resolve()
    from src.dental_detection.host_lifecycle_log import lifecycle_log
    with lifecycle_log(origin) as event:
        event('starting')
        try:
            run_server(args, origin, event)
        except BaseException as exc:
            event('failed', error_type=type(exc).__name__)
            raise
        else:
            event('stopped')


def run_server(args, origin, event):
    from src.dental_detection.api.config import ApiConfig
    from src.dental_detection.api.runtime import api_runtime
    from src.dental_detection.launch_workspace import LaunchWorkspace
    workspace = LaunchWorkspace(origin).selected()
    if workspace != origin:
        print(f"Using restored workspace: {workspace}", flush=True)
    config = ApiConfig(host=args.host, port=args.port, frontend_dist=None if args.api_only else args.frontend_dist,
                       host_control=not args.disable_host_control, launch_workspace=str(origin),
                       transport='lan-https' if args.lan_https else 'lan-http' if args.lan_http else 'loopback-http',
                       allowed_clients=tuple(args.allow_client), require_current_workspace=args.require_current_workspace)
    tls_context = None
    if args.lan_https:
        from src.dental_detection.tls_host import prepare_host_tls
        try:
            tls_context, _ = prepare_host_tls(args.tls_cert, args.tls_key, args.tls_ca, config.host,
                                              workspaces=(origin, workspace))
        except (OSError, ValueError):
            raise ValueError('TLS certificate or private-key permission validation failed; LAN was not enabled') from None
    import uvicorn
    from src.dental_detection.host_credentials import prompt_key
    server = None

    def request_shutdown():
        if server is None:
            raise ValueError('Server is still starting')
        event('shutdown_requested')
        server.should_exit = True

    class LoggedServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                event('ready')

    with api_runtime(workspace, config, credential_prompt=prompt_key, shutdown_callback=request_shutdown) as app:
        if config.transport != 'loopback-http' and (app.state.frontend_build is None or app.state.frontend_build.mode != 'application'):
            raise ValueError('LAN requires an application-mode frontend build')
        server_config = uvicorn.Config(app, host=config.host, port=config.port,
            workers=config.workers, proxy_headers=False)
        if tls_context is not None:
            # Pinned Uvicorn loads once before serving. Reuse the exact verified
            # SSLContext instead of reopening certificate/key paths after proof.
            server_config.load()
            server_config.ssl = tls_context
            server_config.ssl_certfile = args.tls_cert  # is_ssl/logging only; loaded is already True.
        server = LoggedServer(server_config)
        server.run()
    print('API stopped; background work drained and workspace lock released.', flush=True)


if __name__ == "__main__":
    main()
