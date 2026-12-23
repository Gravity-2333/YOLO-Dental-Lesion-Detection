"""Authorized image assets opened once and verified before transfer."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
from typing import BinaryIO

from PIL import Image, UnidentifiedImageError

from ..review_store import ReviewStore, ReviewNotFound
from ..settings_store import APP_DATA_DIR_NAMES
from ..upload_store import safe_managed_path

RASTER_TYPES = {"PNG": ("image/png", "png"), "JPEG": ("image/jpeg", "jpg"),
                "WEBP": ("image/webp", "webp"), "BMP": ("image/bmp", "bmp"),
                "TIFF": ("image/tiff", "tiff")}


class AssetUnavailable(ValueError):
    pass


@dataclass
class OpenAsset:
    stream: BinaryIO
    media_type: str
    filename: str
    byte_size: int
    sha256: str


class AssetQueries:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.store = ReviewStore(self.root)

    def open(self, owner, asset_id):
        with self.store.connection() as connection:
            row = connection.execute("""SELECT a.* FROM image_assets a
                JOIN detection_tasks t ON t.id=a.task_id AND t.owner_user_id=a.owner_user_id AND t.patient_id=a.patient_id
                WHERE a.id=? AND a.owner_user_id=?""", (asset_id, owner)).fetchone()
            if row is None:
                raise ReviewNotFound("Asset not found")
            key = row["storage_key"]
            parts = PurePosixPath(key).parts
            if not parts or parts[0] not in set(APP_DATA_DIR_NAMES) - {"workspace"} or any(
                    part in {".", ".."} for part in key.split("/")) or "\\" in key or ":" in key:
                raise AssetUnavailable("Invalid managed image key")
            stream = None
            try:
                path = safe_managed_path(self.root, key)
                descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
                stream = os.fdopen(descriptor, "rb")
                info = os.fstat(stream.fileno())
                current = path.lstat()
                if not stat.S_ISREG(info.st_mode) or current.st_ino != info.st_ino or info.st_size != row["byte_size"]:
                    raise AssetUnavailable("Asset changed")
                if path.is_symlink() or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise AssetUnavailable("Linked asset")
                checksum = hashlib.sha256()
                while chunk := stream.read(1024 * 1024):
                    checksum.update(chunk)
                if checksum.hexdigest() != row["sha256"]:
                    raise AssetUnavailable("Asset digest mismatch")
                stream.seek(0)
                # A duplicate handle lets Pillow inspect the header without closing
                # the handle that is carried into the response.
                with os.fdopen(os.dup(stream.fileno()), "rb") as header_stream:
                    with Image.open(header_stream) as image:
                        kind, size = image.format, image.size
                if kind not in RASTER_TYPES or size != (row["width"], row["height"]):
                    raise AssetUnavailable("Invalid image asset")
                stream.seek(0)
                media_type, suffix = RASTER_TYPES[kind]
                result = OpenAsset(stream, media_type, f"{asset_id}.{suffix}", info.st_size, checksum.hexdigest())
                stream = None
                return result
            except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
                raise AssetUnavailable("Asset unavailable") from exc
            finally:
                if stream is not None:
                    stream.close()
