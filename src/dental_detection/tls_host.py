"""Windows host-only TLS material gate, before any network listener starts."""
import base64
import os
from pathlib import Path
import subprocess

from .host_control_files import private_directory
from .tls_preflight import inspect_tls_certificate


def prepare_host_tls(certfile, keyfile, cafile, host, *, workspaces):
    key = Path(keyfile).expanduser().absolute()
    for root in workspaces:
        root = Path(root).resolve()
        if key.resolve().is_relative_to(root):
            raise ValueError('TLS private key must be outside workspace backup roots')
    validate_private_key(key)
    context, details = inspect_tls_certificate(certfile, keyfile, cafile, host)
    details['not_checked'].remove('private-key ACL')
    details['private_key_acl'] = True
    return context, details


def validate_private_key(keyfile):
    """Read-only Windows ACL check shared by server and CA private keys."""
    key = Path(keyfile).expanduser().absolute()
    private_directory(key.parent, create=False)
    script = Path(__file__).resolve().parents[2] / 'scripts/check_private_tls_key.ps1'
    program = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    encoded = base64.b64encode(script.read_text(encoding='utf-8').encode('utf-16-le')).decode('ascii')
    result = subprocess.run([str(program), '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                            env=dict(os.environ, DENTAL_TLS_KEY=str(key)), capture_output=True,
                            timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode or result.stdout.strip() != b'{"private":true}':
        raise ValueError('TLS private-key permissions could not be verified')
