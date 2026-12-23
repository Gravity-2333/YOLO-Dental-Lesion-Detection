"""Explicit mkcert host operation; no trust installation or listener activation."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from .api.transport import local_address
from .host_control_files import private_directory
from .launch_workspace import LaunchWorkspace
from .tls_host import prepare_host_tls, validate_private_key


def checked_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Absolute paths without parent traversal required')
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if part.is_symlink() or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            raise ValueError('Linked issuance paths are not supported')
    return path


def tool_digest(path):
    if not path.is_file() or not 0 < path.stat().st_size <= 32 * 1024 * 1024:
        raise ValueError('Invalid mkcert executable')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def issue_certificate(executable, expected_sha256, ca_directory, target, host, workspace, *, new_ca=False):
    if not re.fullmatch('[0-9a-fA-F]{64}', expected_sha256):
        raise ValueError('Explicit expected executable SHA256 required')
    address = str(local_address(host))
    executable, ca, target, workspace = map(checked_path, (executable, ca_directory, target, workspace))
    if not workspace.is_dir():
        raise ValueError('Workspace anchor must exist')
    selection = LaunchWorkspace(workspace).read(create_control=False)
    active = Path(selection['active']) if selection else workspace
    excluded = (Path(__file__).resolve().parents[2], workspace.resolve(), active.resolve())
    for path in (ca, target):
        if any(path.resolve().is_relative_to(root) or root.is_relative_to(path.resolve()) for root in excluded):
            raise ValueError('Certificate material must be outside project and workspace trees')
    if ca == target or ca in target.parents or target in ca.parents:
        raise ValueError('CA and server directories must be separate and non-nested')
    if target.exists() or not target.parent.is_dir():
        raise ValueError('Server target must be new with an existing parent')
    if new_ca:
        if ca.exists() or not ca.parent.is_dir():
            raise ValueError('New CA directory must not exist and its parent must exist')
    else:
        private_directory(ca, create=False)
        checked_path(ca / 'rootCA.pem')
        checked_path(ca / 'rootCA-key.pem')
        if not (ca / 'rootCA.pem').is_file():
            raise ValueError('Existing CA certificate required')
        validate_private_key(ca / 'rootCA-key.pem')
    expected_sha256 = expected_sha256.lower()
    if tool_digest(executable) != expected_sha256:
        raise ValueError('mkcert executable digest mismatch')
    environment = dict(os.environ, CAROOT=str(ca), TRUST_STORES='system')

    def invoke(arguments):
        completed = subprocess.run([str(executable), *arguments], env=environment, cwd=executable.parent,
                                   capture_output=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
        if completed.returncode:
            raise ValueError('mkcert failed; existing materials were not activated')
        return completed.stdout.decode('utf-8').strip()

    if invoke(['-version']) != 'v1.4.4' or tool_digest(executable) != expected_sha256:
        raise ValueError('mkcert v1.4.4 with the expected digest required')
    ca_before = None if new_ca else (ca / 'rootCA.pem').read_bytes()
    if new_ca:
        private_directory(ca, create=True)
    private_directory(target, create=True)
    report = dict(format_version=1, status='running', activated=False, system_trust_installed=False,
                  tool_version='v1.4.4', tool_sha256=expected_sha256, host=address, new_ca=new_ca)

    def persist():
        pending = target / 'issuance-report.pending'
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        pending.replace(target / 'issuance-report.json')

    persist()
    try:
        cert, key = target / 'server.pem', target / 'server-key.pem'
        invoke(['-cert-file', str(cert), '-key-file', str(key), address, 'localhost'])
        if tool_digest(executable) != expected_sha256:
            raise ValueError('mkcert executable changed during issuance')
        if ca_before is not None and (ca / 'rootCA.pem').read_bytes() != ca_before:
            raise ValueError('Existing CA certificate changed')
        validate_private_key(checked_path(ca / 'rootCA-key.pem'))
        _, details = prepare_host_tls(cert, key, ca / 'rootCA.pem', address, workspaces=excluded)
        report.update(status='completed', certificate=details)
        persist()
        return report
    except BaseException as exc:
        report.update(status='failed', error_type=type(exc).__name__)
        persist()
        raise
