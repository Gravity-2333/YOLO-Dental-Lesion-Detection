"""Serve a startup snapshot of manifest-listed frontend files, never workspace files."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import stat
from types import MappingProxyType
from typing import Mapping

from fastapi import Request
from starlette.responses import Response

from .errors import ApiError

BUILD_EXEMPT_WRITES = frozenset({"/api/v1/session/login", "/api/v1/session/logout", "/api/v1/session/refresh", "/api/v1/edit-lease/release"})


def document_build_headers(schema):
    for path, operations in schema["paths"].items():
        if path in BUILD_EXEMPT_WRITES:
            continue
        for method, operation in operations.items():
            if method.lower() not in {"post", "put", "patch", "delete"}:
                continue
            parameters = operation.setdefault("parameters", [])
            for name in ("X-Client-Build-ID", "X-API-Schema-SHA256"):
                parameters.append({"name": name, "in": "header", "required": False,
                    "description": "提供Vue构建的主机要求此兼容头；API-only开发模式不要求。",
                    "schema": {"type": "string"}})


@dataclass(frozen=True)
class FrontendBuild:
    build_id: str
    schema_sha256: str
    mode: str
    files: Mapping[str, tuple[bytes, str, str]]


def load_frontend(directory) -> FrontendBuild:
    supplied = Path(directory).expanduser().absolute()
    # Reject reparse points in the explicitly configured path, including its parents.
    for part in (supplied, *supplied.parents):
        details = part.lstat()
        if part.is_symlink() or getattr(details, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ValueError("Frontend directory cannot contain links")
    root = supplied.resolve(strict=True)

    def read(relative):
        path = PurePosixPath(relative)
        if path.is_absolute() or "\\" in relative or any(segment in {"", ".", ".."} for segment in path.parts):
            raise ValueError("Invalid frontend manifest path")
        target = root.joinpath(*path.parts)
        for part in (target, *target.parents):
            if part == root:
                break
            details = part.lstat()
            if part.is_symlink() or getattr(details, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise ValueError("Frontend file cannot contain links")
        if not target.resolve(strict=True).is_relative_to(root) or not target.is_file() or target.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Invalid frontend file")
        return target.read_bytes()

    metadata = json.loads(read("build-meta.json"))
    if (not isinstance(metadata, dict) or set(metadata) != {"build_id", "api_schema_sha256", "mode"}
            or not isinstance(metadata["build_id"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", metadata["build_id"])
            or not isinstance(metadata["api_schema_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", metadata["api_schema_sha256"])
            or metadata["mode"] not in {"layout-preview", "application"}):
        raise ValueError("Invalid frontend build metadata")
    manifest = json.loads(read(".vite/manifest.json"))
    if not isinstance(manifest, dict) or "index.html" not in manifest:
        raise ValueError("Frontend entry missing")
    allowed = {"index.html", "third-party-notices.txt"}
    for entry in manifest.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise ValueError("Invalid frontend manifest entry")
        allowed.add(entry["file"])
        for key in ("css", "assets"):
            values = entry.get(key, [])
            if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
                raise ValueError("Invalid frontend manifest assets")
            allowed.update(values)
    mime = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".txt": "text/plain",
            ".woff": "font/woff", ".woff2": "font/woff2", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp"}
    files = {}
    total = 0
    for relative in sorted(allowed):
        if relative not in {"index.html", "third-party-notices.txt"} and not relative.startswith("assets/"):
            raise ValueError("Frontend asset must be under assets")
        content = read(relative)
        content_type = mime.get(PurePosixPath(relative).suffix)
        if content_type is None:
            raise ValueError("Unsupported frontend asset type")
        total += len(content)
        if total > 64 * 1024 * 1024:
            raise ValueError("Frontend build exceeds startup snapshot limit")
        files[relative] = (content, content_type, sha256(content).hexdigest())
    return FrontendBuild(metadata["build_id"], metadata["api_schema_sha256"], metadata["mode"], MappingProxyType(files))


def install_frontend_routes(app):
    @app.get("/", include_in_schema=False)
    @app.get("/{frontend_path:path}", include_in_schema=False)
    def frontend(request: Request, frontend_path: str = ""):
        build = request.app.state.frontend_build
        if build is None or frontend_path == "api" or frontend_path.startswith("api/"):
            raise ApiError("resource_not_found")
        selected = frontend_path
        if selected not in build.files:
            # Missing assets / files must never receive an HTML success response.
            if selected.startswith(("assets/", ".")) or "." in selected or "\\" in selected:
                raise ApiError("resource_not_found")
            selected = "index.html"
        content, media_type, digest = build.files[selected]
        immutable = selected.startswith("assets/") and re.search(r"-[A-Za-z0-9_-]{8,}\.", selected)
        return Response(content, media_type=media_type, headers={
            "Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-store",
            "ETag": f'"{digest}"', "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        })
