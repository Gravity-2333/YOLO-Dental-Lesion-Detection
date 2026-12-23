"""PC34: real HTTPS preflight CLI in a new environment, without a listener."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from uuid import uuid4

from p0_runtime import ROOT, isolated_runtime
from p4_tls_fixture import create_material


def main():
    with isolated_runtime('P4-03/pc34-' + datetime.now().strftime('%Y%m%d-%H%M%S')) as (output, temporary):
        for name in ('ultralytics', 'matplotlib', 'gradio'):
            (temporary / name).mkdir()
        from src.dental_detection.host_control_files import private_directory
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.workspace_initialization import initialize_workspace
        home = output / 'home'
        home.mkdir()
        passwords = PasswordStore(home / 'YOLO-Dental-Lesion-Detection/security/password.json')
        passwords.initialize(uuid4().hex, 'synthetic-preflight-' + uuid4().hex)
        root = output / 'workspace'
        initialize_workspace(root, passwords)
        material = private_directory(output / 'tls', create=True)
        certificate, key, ca = create_material(material)
        database = root / 'workspace/workspace.sqlite3'
        protected = (passwords.path, database, certificate, ca)
        before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in protected}
        key_before = key.read_bytes()  # Comparison only; never persist a private-key digest.
        executable = Path(sys.executable)
        environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                           LOCALAPPDATA=str(home / 'AppData/Local'), PYTHONIOENCODING='utf-8',
                           PYTHONDONTWRITEBYTECODE='1')
        result = dict(id='PC34', passed=False, scope='real HTTPS preflight CLI; no server startup')
        try:
            command = [str(executable), str(ROOT / 'scripts/preflight.py'),
                       '--frontend-dist', str(ROOT / 'artifacts/P5-01/build-command-20261025/application'),
                       '--workspace', str(root), '--port', '8010', '--host', '127.0.0.1', '--lan-https',
                       '--allow-client', '127.0.0.1/32', '--tls-cert', str(certificate),
                       '--tls-key', str(key), '--tls-ca', str(ca)]
            run = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True,
                                 timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
            (output / 'preflight.json').write_bytes(run.stdout)
            (output / 'preflight.stderr').write_bytes(run.stderr)
            assert run.returncode == 0
            report = json.loads(run.stdout.decode('utf-8-sig'))
            assert report['passed'] and all(item['passed'] for item in report['checks'])
            checks = {item['name']: item for item in report['checks']}
            assert checks['transport']['detail']['origin'] == 'https://127.0.0.1:8010'
            assert checks['transport']['detail']['secure_cookies'] is True
            assert checks['tls']['detail']['private_key_acl'] is True
            assert checks['tls']['detail']['socket_opened'] is False
            assert 'LAN reachability and device trust' in report['not_checked']
            assert 'tls' not in report['not_checked']
            for path in protected:
                assert hashlib.sha256(path.read_bytes()).hexdigest() == before[str(path)]
            assert key.read_bytes() == key_before
            assert not (root / '.api-writer.lock').exists()
            assert not (root / '.host-control.json').exists()
            assert not (home / 'AppData/Local/YOLO-Dental-Lesion-Detection-host-control').exists()
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(('127.0.0.1', 8010))
            # Render the same receipt, not a second execution of the probes.
            from preflight import format_text
            (output / 'preflight-rendered.txt').write_text(format_text(report), encoding='utf-8')
            result.update(passed=True, exit_code=run.returncode, checks=len(report['checks']),
                          protected_files_unchanged=True, key_unchanged=True,
                          port_released=True, private_control_not_created=True)
        except BaseException as exc:
            result['error_type'] = type(exc).__name__
            raise
        finally:
            key.unlink()  # Only this verifier's freshly generated, untrusted synthetic key.
            result['synthetic_key_destroyed'] = not key.exists()
            (output / 'PC34.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(dict(output=str(output), **result)))


if __name__ == '__main__':
    main()
