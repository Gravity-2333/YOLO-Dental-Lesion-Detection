"""Read the fixed runtime identity without importing model or GPU libraries."""
import ast
import hashlib
import os
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import subprocess
import sys

from .model_contract import file_sha256
from .runtime_paths import CUSTOM_ULTRALYTICS_PATH, ensure_project_ultralytics_path


class RuntimeIdentityError(ValueError):
    pass


def prepare_model_runtime():
    """API model operations use installed local dependencies, never pip updates.

    This only controls Ultralytics. Explicit optional AI requests remain under
    the separate AI client policy and are not blocked by a global socket patch.
    """
    os.environ["YOLO_AUTOINSTALL"] = "false"
    os.environ["YOLO_OFFLINE"] = "true"
    for name in ("ultralytics.utils", "ultralytics.utils.checks"):
        module = sys.modules.get(name)
        if module is not None:
            module.AUTOINSTALL = False
            module.ONLINE = False


def runtime_identity():
    root = CUSTOM_ULTRALYTICS_PATH.resolve()
    source = root / "ultralytics/__init__.py"
    ensure_project_ultralytics_path()
    loaded = sys.modules.get("ultralytics")
    if loaded is not None and Path(loaded.__file__).resolve() != source:
        raise RuntimeIdentityError("model_runtime_source_mismatch")
    try:
        git = ["git", "-C", str(root)]
        top_level = subprocess.run(git + ["rev-parse", "--show-toplevel"], check=True,
            capture_output=True, encoding="utf-8", timeout=10).stdout.strip()
        if Path(top_level).resolve() != root:
            raise RuntimeIdentityError("model_runtime_repository_mismatch")
        parsed = ast.parse(source.read_text(encoding="utf-8"))
        release = next(node.value.value for node in parsed.body if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets)
            and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str))
        commit = subprocess.run(git + ["rev-parse", "HEAD"], check=True,
            capture_output=True, encoding="ascii", timeout=10).stdout.strip()
        dirty = bool(subprocess.run(git + ["status", "--porcelain", "-z"], check=True,
            capture_output=True, timeout=10).stdout)
        packages = {name: version(name) for name in ("torch", "numpy", "Pillow", "opencv-python", "ultralytics")}
        files = sorted(path for path in source.parent.rglob("*") if path.suffix in {".py", ".yaml", ".yml"})
        if not files or len(files) > 10000:
            raise RuntimeIdentityError("model_runtime_identity_unavailable")
        content = hashlib.sha256()
        for path in files:
            if path.is_symlink() or not path.is_file():
                raise RuntimeIdentityError("model_runtime_identity_unavailable")
            content.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
            content.update(file_sha256(path).encode("ascii") + b"\0")
    except (OSError, StopIteration, SyntaxError, UnicodeError, PackageNotFoundError, subprocess.SubprocessError) as exc:
        raise RuntimeIdentityError("model_runtime_identity_unavailable") from exc
    for name, expected in (("torch", packages["torch"]), ("numpy", packages["numpy"]),
                           ("PIL", packages["Pillow"]), ("ultralytics", release)):
        module = sys.modules.get(name)
        if module is not None and str(module.__version__) != expected:
            raise RuntimeIdentityError("model_runtime_version_mismatch")
    cv2 = sys.modules.get("cv2")
    if cv2 is not None and cv2.__version__ != ".".join(packages["opencv-python"].split(".")[:3]):
        raise RuntimeIdentityError("model_runtime_version_mismatch")
    return dict(source=str(source), commit=commit, dirty=dirty, content_sha256=content.hexdigest(),
        python=sys.version, executable=sys.executable, source_version=release, packages=packages)
