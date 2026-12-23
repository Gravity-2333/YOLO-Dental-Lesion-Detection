"""Windows owner-only maintenance mailbox; no network or shell interpolation."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from uuid import uuid4

MAX_CONTROL_BYTES = 65536
MARKER = ".host-control.json"


class HostControlError(ValueError):
    pass


def control_path(root, name):
    root = Path(root).resolve()
    if not isinstance(name, str) or "/" in name or "\\" in name or name in {"", ".", ".."}:
        raise HostControlError("Invalid control file name")
    path = root / name
    if path.is_symlink() or path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise HostControlError("Linked control file")
    return path


def private_directory(path, *, create=False):
    if os.name != "nt":
        raise HostControlError("Host control currently requires Windows")
    path = Path(path).absolute()
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise HostControlError("Linked control directory")
    script = Path(__file__).resolve().parents[2] / "scripts/private_control_directory.ps1"
    program = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    environment = dict(os.environ, DENTAL_CONTROL_TARGET=str(path), DENTAL_CONTROL_MODE="create" if create else "check")
    encoded = base64.b64encode(script.read_text(encoding="utf-8").encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run([str(program), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            env=environment, capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HostControlError("Private-directory permission check unavailable") from exc
    if result.returncode or result.stdout.strip() != b'{"private":true}':
        raise HostControlError("Owner-only control directory could not be verified")
    return path


def control_bucket(root, *, create=False, allow_missing=False):
    home = Path(os.environ["LOCALAPPDATA"]).resolve() / "YOLO-Dental-Lesion-Detection-host-control"
    scope = hashlib.sha256(str(Path(root).resolve()).casefold().encode("utf-8")).hexdigest()
    bucket = home / scope
    for folder in (home, bucket):
        if allow_missing and not create:
            try:
                folder.lstat()
            except FileNotFoundError:
                return None
        private_directory(folder, create=create and not folder.exists())
    return bucket


def control_folder(root, run_id, *, create=False):
    """Keep the capability mailbox under the host user's private profile.

    The workspace only contains a public run marker. Even a workspace folder
    with broad local permissions must not allow replacing the mailbox parent.
    """
    if not valid_id(run_id):
        raise HostControlError("Invalid service run identity")
    bucket = control_bucket(root, create=create)
    return private_directory(bucket / run_id, create=create)


def read_json(path, *, max_bytes=MAX_CONTROL_BYTES):
    path = Path(path)
    if path.is_symlink():
        raise HostControlError("Linked control file")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        info, current = os.fstat(stream.fileno()), path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_ino != current.st_ino
                or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or info.st_size > max_bytes):
            raise HostControlError("Invalid control file")
        content = stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HostControlError("Control file too large")
    return json.loads(content)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def checksum(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def publish(path, value, *, replace=False, max_bytes=MAX_CONTROL_BYTES):
    content = canonical(value).encode("utf-8")
    if len(content) > max_bytes:
        raise HostControlError("Control payload too large")
    path = Path(path)
    if path.exists() and not replace:
        raise FileExistsError(path)
    pending = control_path(path.parent, "." + uuid4().hex + ".tmp")
    try:
        with pending.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            pending.replace(path)
        else:
            pending.rename(path)  # Windows refuses an existing destination.
    finally:
        pending.unlink(missing_ok=True)


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def command(value):
    if isinstance(value, dict) and value.get('action') == 'password-change':
        from .host_password import password_command
        return password_command(value)
    if not isinstance(value, dict) or value.get("action") not in {"backup", "inspect", "restore", "relocate", "model-check", "model-register", "ai-configure", "ai-test", "asset-audit", "shutdown"}:
        raise HostControlError("Unknown host operation")
    if value["action"] == "ai-test":
        if (set(value) != {"action", "expected_revision", "target"}
                or type(value["expected_revision"]) is not int or value["expected_revision"] < 0
                or value["target"] not in {"main", "task"}):
            raise HostControlError("AI test requires an expected configuration revision and target")
        return value
    if value["action"] == "ai-configure":
        from .host_ai import configure_command
        return configure_command(value)
    if value["action"] == "relocate":
        if (set(value) != {"action", "target"} or not isinstance(value["target"], str)
                or not 1 <= len(value["target"]) <= 4096 or not Path(value["target"]).is_absolute()):
            raise HostControlError("Relocation requires an absolute new directory")
        return value
    if value["action"] == "model-register":
        if (set(value) != {"action", "check_run_id", "check_request_id", "expected_revision", "name", "make_default"}
                or not valid_id(value["check_run_id"]) or not valid_id(value["check_request_id"])
                or type(value["expected_revision"]) is not int or value["expected_revision"] < 0
                or not isinstance(value["name"], str) or not 1 <= len(value["name"].strip()) <= 120
                or type(value["make_default"]) is not bool):
            raise HostControlError("Model registration requires preflight identity, name and configuration revision")
        return value
    if value["action"] == "model-check":
        if (set(value) != {"action", "path", "expected_sha256"} or not isinstance(value["path"], str)
                or not 1 <= len(value["path"]) <= 4096 or not isinstance(value["expected_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", value["expected_sha256"])):
            raise HostControlError("Model check requires a local path and expected digest")
        return value
    fields = {"action"} if value["action"] in {"backup", "asset-audit", "shutdown"} else {"action", "archive"}
    if value["action"] == "restore":
        fields |= {"target", "expected_sha256"}
    if set(value) != fields:
        raise HostControlError("Invalid host operation fields")
    if "archive" in value and (not isinstance(value["archive"], str) or not 1 <= len(value["archive"]) <= 4096):
        raise HostControlError("Invalid host archive path")
    if value["action"] == "restore" and (
            not isinstance(value["target"], str) or not 1 <= len(value["target"]) <= 4096
            or not isinstance(value["expected_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", value["expected_sha256"])):
        raise HostControlError("Restore requires a target and inspected archive digest")
    return value
