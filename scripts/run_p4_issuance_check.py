"""EV25: actual fixed-tool first issuance outside the repo, without installing trust."""
from datetime import datetime
import json
import os
import stat
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    output = ROOT / 'artifacts/P4-03' / ('ev25-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    output.mkdir()
    tool_dir = ROOT / 'artifacts/P4-03/mkcert-tool-20261027'
    metadata = json.loads((tool_dir / 'download.json').read_text(encoding='utf-8-sig'))
    temp_parent = Path(tempfile.gettempdir()).resolve()
    temporary = Path(tempfile.mkdtemp(prefix='dental-ev25-', dir=temp_parent)).resolve()
    assert temporary.is_relative_to(temp_parent) and not temporary.is_relative_to(ROOT)
    home, workspace = temporary / 'home', temporary / 'workspace'
    home.mkdir()
    workspace.mkdir()
    ca, target = temporary / 'ca', temporary / 'server'
    environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                       LOCALAPPDATA=str(home / 'AppData/Local'), PYTHONIOENCODING='utf-8')
    executable = Path(sys.executable)
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'

    def trust_snapshot():
        command = """$ErrorActionPreference='Stop'
$items = foreach ($location in @('CurrentUser', 'LocalMachine')) {
    $store = New-Object Security.Cryptography.X509Certificates.X509Store('Root', $location)
    try {
        $store.Open([Security.Cryptography.X509Certificates.OpenFlags]::ReadOnly)
        foreach ($certificate in $store.Certificates) { $location + ':' + $certificate.Thumbprint }
    } finally { $store.Close() }
}
$value=[string]::Join('|',@($items | Sort-Object))
$hash=[Security.Cryptography.SHA256]::Create()
[BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($value)))
"""
        run = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command', command],
                             capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
        if run.returncode:
            (output / 'trust-snapshot.stderr').write_bytes(run.stderr)
            raise RuntimeError('Read-only trust snapshot failed')
        return run.stdout.strip()

    result = dict(id='EV25', passed=False, temporary=str(temporary), tool_sha256=metadata['sha256'])
    try:
        before = trust_snapshot()
        run = subprocess.run([str(executable), str(ROOT / 'scripts/issue_lan_certificate.py'),
            '--mkcert', str(tool_dir / 'mkcert-v1.4.4-windows-amd64.exe'), '--expected-sha256', metadata['sha256'],
            '--ca-directory', str(ca), '--new-ca', '--target', str(target), '--host', '127.0.0.1',
            '--workspace', str(workspace)], cwd=ROOT, env=environment, capture_output=True, timeout=150,
            creationflags=subprocess.CREATE_NO_WINDOW)
        (output / 'issuance.stdout').write_bytes(run.stdout)
        (output / 'issuance.stderr').write_bytes(run.stderr)
        assert run.returncode == 0
        report = json.loads(run.stdout.decode('utf-8-sig'))
        assert report['status'] == 'completed' and not report['activated']
        assert not report['system_trust_installed']
        assert report['certificate']['passed'] and report['certificate']['private_key_acl']
        assert report['certificate']['ip_and_localhost_san']
        assert trust_snapshot() == before
        for path in (ca / 'rootCA.pem', target / 'server.pem', target / 'issuance-report.json'):
            (output / path.name).write_bytes(path.read_bytes())
        result.update(passed=True, cli_exit_code=0, root_stores_unchanged=True, activated=False,
                      certificate_sha256=report['certificate']['certificate_sha256'])
    except BaseException as exc:
        result['error_type'] = type(exc).__name__
        raise
    finally:
        # Remove only the two expected keys in this exact newly created temp root.
        for path in (ca / 'rootCA-key.pem', target / 'server-key.pem'):
            assert path.resolve().is_relative_to(temporary) and not path.is_symlink()
            if path.exists():
                path.chmod(stat.S_IREAD | stat.S_IWRITE)
            path.unlink(missing_ok=True)
        result['temporary_private_keys_destroyed'] = True
        (output / 'EV25.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(dict(output=str(output), **result)))


if __name__ == '__main__':
    main()
