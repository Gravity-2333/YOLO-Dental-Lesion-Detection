"""EV28: synthetic workspace, real LAN HTTP launcher, login and clean stop."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True)
    parser.add_argument('--port', type=int, default=8012)
    parser.add_argument('--frontend-dist', type=Path, required=True)
    args = parser.parse_args()
    import httpx
    import psutil
    sys.path.insert(0, str(ROOT))
    from src.dental_detection.api.config import ApiConfig
    config = ApiConfig(host=args.host, port=args.port, transport='lan-http',
                       allowed_clients=(args.host + '/32',))
    assert any(a.family == socket.AF_INET and a.address == args.host
               for addresses in psutil.net_if_addrs().values() for a in addresses)
    build = args.frontend_dist.resolve(strict=True)
    metadata = json.loads((build / 'build-meta.json').read_text(encoding='utf-8'))
    assert metadata['mode'] == 'application'
    output = ROOT / 'artifacts/P4-04' / ('ev28-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    output.mkdir(parents=True, exist_ok=False)
    home, workspace = output / 'home', output / 'workspace'
    home.mkdir()
    environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
        LOCALAPPDATA=str(home / 'AppData/Local'), PYTHONIOENCODING='utf-8',
        GRADIO_ANALYTICS_ENABLED='False', YOLO_CONFIG_DIR=str(output / 'ultralytics'),
        MPLCONFIGDIR=str(output / 'matplotlib'), GRADIO_TEMP_DIR=str(output / 'gradio'))
    executable = Path(sys.executable)
    password = secrets.token_urlsafe(32)
    preparation = '''import json,sys
from pathlib import Path
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.workspace_initialization import initialize_workspace
data=json.load(sys.stdin)
passwords=PasswordStore()
passwords.initialize(data['owner'],data['password'])
initialize_workspace(Path(data['workspace']),passwords)
'''
    result = dict(id='EV28', passed=False, host=args.host, port=args.port,
                  scope='host connects to its own LAN IPv4 address; not a remote device',
                  build_id=metadata['build_id'])
    process = None

    def port_free():
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((args.host, args.port))

    def stop():
        reply = subprocess.run([str(executable), str(ROOT / 'scripts/host_maintenance.py'),
            '--workspace', str(workspace), '--timeout', '15', 'shutdown'],
            cwd=ROOT, env=environment, capture_output=True, timeout=25,
            creationflags=subprocess.CREATE_NO_WINDOW)
        (output / 'stop.stdout').write_bytes(reply.stdout)
        (output / 'stop.stderr').write_bytes(reply.stderr)
        return reply.returncode

    try:
        port_free()
        prepared = subprocess.run([str(executable), '-c', preparation], cwd=ROOT, env=environment,
            input=json.dumps(dict(owner=uuid4().hex, password=password, workspace=str(workspace))),
            text=True, capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        (output / 'prepare.stderr').write_text(prepared.stderr, encoding='utf-8')
        assert prepared.returncode == 0, 'Synthetic initialization failed'
        with (output / 'server.log').open('xb') as log:
            process = subprocess.Popen([str(executable), str(ROOT / 'scripts/start_api.py'),
                '--workspace', str(workspace), '--frontend-dist', str(build),
                '--host', args.host, '--port', str(args.port), '--lan-http',
                '--allow-client', config.allowed_clients[0]], cwd=ROOT, env=environment,
                stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            result['launcher_pid'] = process.pid
            with httpx.Client(base_url=config.origin, trust_env=False, timeout=5) as client:
                deadline = time.monotonic() + 45
                while True:
                    assert process.poll() is None, 'Launcher stopped before readiness'
                    try:
                        page = client.get('/')
                        page.raise_for_status()
                        break
                    except httpx.ConnectError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(.2)
                assert 'text/html' in page.headers['content-type']
                bootstrap = client.get('/api/v1/session/bootstrap')
                bootstrap.raise_for_status()
                login = client.post('/api/v1/session/login', json={'password': password},
                    headers={'Origin': config.origin, 'X-CSRF-Token': bootstrap.json()['csrf_token']})
                login.raise_for_status()
                cookies = login.headers.get_list('set-cookie')
                assert cookies and all('secure' not in c.lower() for c in cookies)
                headers = {'X-Client-Build-ID': metadata['build_id'],
                           'X-API-Schema-SHA256': metadata['api_schema_sha256']}
                application = client.get('/api/v1/application', headers=headers)
                application.raise_for_status()
                assert application.json()['compatible']
                patients = client.get('/api/v1/patients', headers=headers)
                patients.raise_for_status()
                assert patients.json()['items'] == []
                result.update(html_served=True, login=True, http_cookie=True,
                              compatible=True, empty_patients=True)
            assert stop() == 0
            result['exit_code'] = process.wait(timeout=45)
            assert process.returncode == 0
        port_free()
        assert not (workspace / '.host-control.json').exists()
        result.update(passed=True, port_released=True)
    except BaseException as exc:
        result['error_type'] = type(exc).__name__
        raise
    finally:
        if process is not None and process.poll() is None:
            stop()
            process.wait(timeout=45)
        (output / 'EV28.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(dict(output=str(output), **result)), flush=True)


if __name__ == '__main__':
    main()
