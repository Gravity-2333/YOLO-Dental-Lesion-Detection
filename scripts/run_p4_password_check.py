"""EV26: real launcher plus a separately driven interactive password CLI."""
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4

from p0_runtime import ROOT, isolated_runtime

OLD = 'EV26-synthetic-old-password!'
NEW = 'EV26-synthetic-new-password!'


def main():
    import httpx
    import psutil
    with isolated_runtime('P4-03/ev26-' + datetime.now().strftime('%Y%m%d-%H%M%S')) as (output, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.workspace_initialization import initialize_workspace
        home, root = output / 'home', output / 'workspace'
        home.mkdir()
        passwords = PasswordStore(home / 'YOLO-Dental-Lesion-Detection/security/password.json')
        passwords.initialize(uuid4().hex, OLD)
        initialize_workspace(root, passwords)
        executable = Path(sys.executable)
        build = ROOT / 'artifacts/P5-01/build-command-20261025/application'
        environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
            LOCALAPPDATA=str(home / 'AppData/Local'), PYTHONIOENCODING='utf-8')
        base = 'http://127.0.0.1:8011'

        def port_free():
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(('127.0.0.1', 8011))

        def stop():
            reply = subprocess.run([str(executable), str(ROOT / 'scripts/host_maintenance.py'),
                '--workspace', str(root), '--timeout', '15', 'shutdown'], cwd=ROOT, env=environment,
                capture_output=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
            (output / 'stop.stdout').write_bytes(reply.stdout)
            (output / 'stop.stderr').write_bytes(reply.stderr)
            return reply.returncode

        def login(client, password):
            pre = client.get('/api/v1/session/bootstrap')
            pre.raise_for_status()
            return client.post('/api/v1/session/login', json={'password': password},
                headers={'Origin': base, 'X-CSRF-Token': pre.json()['csrf_token']})

        def authenticated(client):
            response = client.get('/api/v1/session')
            if response.status_code == 401:
                return False
            response.raise_for_status()
            return response.json()['authenticated']

        port_free()
        process = None
        result = dict(id='EV26', passed=False, scope='real launcher and two HTTP sessions; external TTY CLI')
        try:
            with (output / 'server.log').open('xb') as log:
                process = subprocess.Popen([str(executable), str(ROOT / 'scripts/start_api.py'),
                    '--workspace', str(root), '--frontend-dist', str(build), '--port', '8011'],
                    cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                result['launcher_pid'] = process.pid
                deadline = time.monotonic() + 60
                listener = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError('Launcher exited before readiness')
                    for candidate in [psutil.Process(process.pid), *psutil.Process(process.pid).children(recursive=True)]:
                        try:
                            if any(c.status == 'LISTEN' and c.laddr.port == 8011 for c in candidate.net_connections(kind='tcp')):
                                listener = candidate.pid
                                break
                        except psutil.NoSuchProcess:
                            continue
                    if listener:
                        break
                    time.sleep(.2)
                assert listener is not None
                result['service_pid'] = listener
                with httpx.Client(base_url=base, trust_env=False, timeout=10) as first, \
                        httpx.Client(base_url=base, trust_env=False, timeout=10) as second:
                    one, two = login(first, OLD), login(second, OLD)
                    one.raise_for_status()
                    two.raise_for_status()
                    metadata = json.loads((build / 'build-meta.json').read_text(encoding='utf-8'))
                    headers = {'Origin': base, 'X-CSRF-Token': one.json()['csrf_token'],
                        'X-Client-Build-ID': metadata['build_id'], 'X-API-Schema-SHA256': metadata['api_schema_sha256']}
                    first.post('/api/v1/edit-lease/acquire', headers=headers, json={'tab_id': 'ev26'}).raise_for_status()
                    (output / 'ready.json').write_text(json.dumps(dict(workspace=str(root), home=str(home))), encoding='utf-8')
                    print(json.dumps(dict(ready=True, output=str(output))), flush=True)
                    deadline = time.monotonic() + 240
                    while authenticated(first):
                        if process.poll() is not None or time.monotonic() > deadline:
                            raise RuntimeError('Password change did not arrive while service was live')
                        time.sleep(.5)
                    assert not authenticated(second)
                    assert first.post('/api/v1/edit-lease/acquire', headers=headers,
                                      json={'tab_id': 'ev26'}).status_code == 401
                    assert login(first, OLD).status_code == 401
                    login(first, NEW).raise_for_status()
                    login(second, NEW).raise_for_status()
                    assert authenticated(first)
                    assert authenticated(second)
                    assert passwords.verify(NEW) and not passwords.verify(OLD)
                    result.update(two_old_sessions_revoked=True, old_write_rejected=True,
                                  old_password_rejected=True, two_new_logins=True)
                assert stop() == 0
                result['exit_code'] = process.wait(timeout=45)
                assert process.returncode == 0
            port_free()
            assert not (root / '.host-control.json').exists()
            result.update(passed=True, port_released=True)
        except BaseException as exc:
            result['error_type'] = type(exc).__name__
            raise
        finally:
            if process is not None and process.poll() is None:
                try:
                    stop()
                    process.wait(timeout=25)
                except (OSError, subprocess.TimeoutExpired):
                    for child in psutil.Process(process.pid).children(recursive=True):
                        child.kill()
                    process.kill()
                    process.wait(timeout=10)
                    result['failure_cleanup_exact_tree'] = True
            (output / 'EV26.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(dict(output=str(output), **result)), flush=True)


if __name__ == '__main__':
    main()
