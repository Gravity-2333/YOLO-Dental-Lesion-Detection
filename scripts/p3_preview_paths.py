"""Path/build guards shared only by synthetic browser preparation and startup."""
import hashlib
import json
from pathlib import Path
import stat

from p0_runtime import ROOT


def artifact_path(value):
    path = Path(value).absolute()
    artifacts = ROOT / "artifacts"
    if not path.is_relative_to(artifacts):
        raise ValueError("Preview paths must be inside project artifacts")
    for part in (path, *path.parents):
        if part.is_symlink() or part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Preview paths cannot contain links")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(artifacts.resolve(strict=True)):
        raise ValueError("Preview path escapes project artifacts")
    return resolved


def preview_build(value):
    frontend = artifact_path(value)
    metadata_path = artifact_path(frontend / "build-meta.json")
    artifact_path(frontend / "index.html")
    if metadata_path.stat().st_size > 4096:
        raise ValueError("Invalid build metadata")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    schema = hashlib.sha256((ROOT / "docs/api/openapi.json").read_bytes()).hexdigest()
    if metadata.get("mode") != "application" or metadata.get("api_schema_sha256") != schema:
        raise ValueError("Preview requires an application build matching the current API schema")
    return frontend, metadata
