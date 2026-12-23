"""EV23/24 explicit loopback TLS acceptance; never installs machine trust."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time
from uuid import uuid4

from p0_runtime import ROOT, isolated_runtime
from p4_tls_fixture import create_material


def run(expired=False):
    scenario = 'EV24' if expired else 'EV23'
    with isolated_runtime('P4-03/' + scenario.lower() + '-' + datetime.now().strftime('%Y%m%d-%H%M%S')) as (output, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        from src.dental_detection.host_control_files import private_directory
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.workspace_initialization import initialize_workspace
        import httpx
        import psutil
        home = output / 'home'
        home.mkdir()
        passwords = PasswordStore(home / 'YOLO-Dental-Lesion-Detection/security/password.json')
        password = 'synthetic-tls-' + uuid4().hex
        passwords.initialize(uuid4().hex, password)
        root = output / 'workspace'
        initialize_workspace(root, passwords)
        materials = private_directory(output / 'tls', create=True)
        certificate, key, ca = create_material(materials, expired=expired)
        executable = Path(sys.executable)
        build = ROOT / 'artifacts/P5-01/build-command-20261025/application'
        environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                           LOCALAPPDATA=str(home / 'AppData/Local'), PYTHONIOENCODING='utf-8',
                           PYTHONDONTWRITEBYTECODE='1')
        base = 'https://127.0.0.1:8009'

        def free_port():
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(('127.0.0.1', 8009))

        def stop():
            result = subprocess.run([str(executable), str(ROOT / 'scripts/host_maintenance.py'),
                                     '--workspace', str(root), '--timeout', '15', 'shutdown'],
                                    cwd=ROOT, env=environment, capture_output=True, timeout=25,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            (output / 'stop.stdout').write_bytes(result.stdout)
            (output / 'stop.stderr').write_bytes(result.stderr)
            return result

        free_port()
        process = None
        result = dict(id=scenario, passed=False, expired_fixture=expired,
                      scope='real loopback TLS launcher', system_trust_changed=False)
        try:
            with (output / 'server.log').open('xb') as log:
                process = subprocess.Popen([str(executable), str(ROOT / 'scripts/start_api.py'),
                    '--workspace', str(root), '--frontend-dist', str(build), '--port', '8009', '--lan-https',
                    '--allow-client', '127.0.0.1/32', '--tls-cert', str(certificate), '--tls-key', str(key),
                    '--tls-ca', str(ca)], cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                result['launcher_pid'] = process.pid
                if expired:
                    result['exit_code'] = process.wait(timeout=60)
                    assert process.returncode != 0
                    text = (output / 'server.log').read_text(encoding='utf-8')
                    assert 'TLS certificate or private-key permission validation failed' in text
                    assert 'Started server process' not in text
                    assert not (root / '.api-writer.lock').exists()
                    # Attribute the startup refusal to expiry, not an unrelated
                    # ACL/path failure hidden by the launcher's redacted error.
                    from src.dental_detection.tls_host import prepare_host_tls
                    try:
                        prepare_host_tls(certificate, key, ca, '127.0.0.1', workspaces=(root,))
                    except ssl.SSLCertVerificationError as exc:
                        assert exc.verify_code == 10
                        result['certificate_verify_code'] = exc.verify_code
                    else:
                        raise AssertionError('Expired certificate unexpectedly passed host validation')
                else:
                    deadline = time.monotonic() + 60
                    service = None
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            raise RuntimeError('TLS launcher exited before readiness')
                        for candidate in [psutil.Process(process.pid), *psutil.Process(process.pid).children(recursive=True)]:
                            try:
                                connections = candidate.net_connections(kind='tcp')
                            except psutil.NoSuchProcess:
                                # Permission probes are short-lived descendants;
                                # their exit does not say that the server stopped.
                                continue
                            if any(c.status == 'LISTEN' and c.laddr.port == 8009 for c in connections):
                                service = candidate
                                break
                        if service is not None:
                            break
                        time.sleep(.2)
                    if service is None:
                        raise TimeoutError('TLS readiness')
                    result['service_pid'] = service.pid
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    context.load_verify_locations(cafile=str(ca))
                    with httpx.Client(base_url=base, verify=context, trust_env=False, timeout=15) as client:
                        page = client.get('/')
                        assert page.status_code == 200
                        bootstrap = client.get('/api/v1/session/bootstrap')
                        bootstrap.raise_for_status()
                        assert 'Secure' in bootstrap.headers['set-cookie']
                        login = client.post('/api/v1/session/login', json={'password': password}, headers={
                            'Origin': base, 'X-CSRF-Token': bootstrap.json()['csrf_token']})
                        login.raise_for_status()
                        assert all('Secure' in item for item in login.headers.get_list('set-cookie'))
                        assert client.get('/api/v1/session').json()['authenticated']
                        patients = client.get('/api/v1/patients')
                        patients.raise_for_status()
                        assert patients.json()['items'] == []
                        result.update(https_page=200, login=200, authenticated=True, secure_cookies=True)
                    stopped = stop()
                    assert stopped.returncode == 0
                    receipt = json.loads(stopped.stdout.decode('utf-8-sig'))
                    assert receipt['status'] == 'succeeded' and receipt['result']['shutdown_requested']
                    result['exit_code'] = process.wait(timeout=45)
                    assert process.returncode == 0
            assert not (root / '.host-control.json').exists()
            free_port()
            result.update(passed=True, port_released=True)
        except BaseException as exc:
            result['error_type'] = type(exc).__name__
            raise
        finally:
            if process is not None and process.poll() is None:
                try:
                    deadline = time.monotonic() + 20
                    while (process.poll() is None and not (root / '.host-control.json').exists()
                           and time.monotonic() < deadline):
                        time.sleep(.2)
                    result['failure_cleanup_shutdown'] = stop().returncode
                    process.wait(timeout=20)
                except (OSError, subprocess.TimeoutExpired):
                    for child in psutil.Process(process.pid).children(recursive=True):
                        child.kill()
                    process.kill()
                    process.wait(timeout=10)
                    result['failure_cleanup_exact_tree'] = True
            key.unlink()  # Only this newly generated synthetic key; CA private key never left memory.
            result['synthetic_server_key_destroyed'] = not key.exists()
            (output / (scenario + '.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(dict(output=str(output), **result)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--expired', action='store_true')
    run(parser.parse_args().expired)
