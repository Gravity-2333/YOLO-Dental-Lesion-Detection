"""Private, bounded, sequential image ingestion; uploads are excluded from backups."""
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import stat
from uuid import uuid4
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

from .image_pixels import to_rgb8
from .model_contract import file_sha256
from .review_store import canonical, now
from .workspace_maintenance import persistence_guard

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_BATCH_BYTES = 250 * 1024 * 1024
MAX_DECODE_PIXELS = 40_000_000
MAX_NORMAL_PIXELS = 12_000_000
MAX_METADATA_BYTES = 16 * 1024


class UploadTooLarge(ValueError):
    pass


class UploadNotFound(ValueError):
    pass


def safe_managed_path(root, relative):
    root = Path(root).resolve()
    path = root / relative
    if not path.resolve().is_relative_to(root):
        raise ValueError("Invalid managed asset path")
    for part in (path, *path.parents):
        if part == root:
            break
        if part.exists():
            info = part.lstat()
            if part.is_symlink() or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("Linked managed asset path")
    return path


class UploadStore:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def _path(self, upload, suffix):
        if not re.fullmatch(r"[a-f0-9]{32}", upload):
            raise UploadNotFound("Upload not found")
        return safe_managed_path(self.root, f".api-uploads/{upload}{suffix}")

    def create(self, owner, stream, filename, *, batch_bytes=0):
        """Read one stream. Caller accumulates bytes_read even for invalid images."""
        upload = uuid4().hex
        incoming = self._path(upload, ".incoming")
        image_path = self._path(upload, ".png")
        metadata_path = self._path(upload, ".json")
        consumed = 0
        published = False
        decoding = False
        with persistence_guard(write=True):
            incoming.parent.mkdir(parents=True, exist_ok=True)
            try:
                with incoming.open("xb") as destination:
                    while chunk := stream.read(1024 * 1024):
                        consumed += len(chunk)
                        if consumed > MAX_UPLOAD_BYTES or batch_bytes + consumed > MAX_BATCH_BYTES:
                            raise UploadTooLarge("Upload exceeds limit")
                        destination.write(chunk)
                decoding = True
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(incoming) as source:
                        source_format = source.format
                        upload_width, upload_height = source.size
                        orientation = source.getexif().get(274, 1)
                        orientation = orientation if type(orientation) is int and 1 <= orientation <= 8 else 1
                        if source_format not in {"PNG", "JPEG"}:
                            raise ValueError("Only actual PNG/JPEG images are accepted")
                        if upload_width * upload_height > MAX_DECODE_PIXELS:
                            raise UploadTooLarge("Decoded image exceeds limit")
                        if getattr(source, "n_frames", 1) != 1:
                            raise ValueError("Animated images are not supported")
                        source.load()
                        oriented = ImageOps.exif_transpose(source)
                        try:
                            oriented_size = oriented.size
                            rgb = to_rgb8(oriented)
                        finally:
                            if oriented is not source:
                                oriented.close()
                    try:
                        decoding = False
                        width, height = rgb.size
                        if width * height > MAX_NORMAL_PIXELS:
                            scale = (MAX_NORMAL_PIXELS / (width * height)) ** 0.5
                            resized = rgb.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS)
                            rgb.close()
                            rgb = resized
                        # Rebuild from pixels so EXIF/ICC/text metadata cannot propagate.
                        clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
                        try:
                            with image_path.open("xb") as output:
                                clean.save(output, format="PNG")
                        finally:
                            clean.close()
                        width, height = rgb.size
                    finally:
                        rgb.close()
                record = dict(upload_id=upload, owner_id=owner, created_at=now(), original_bytes=consumed,
                              original_name=str(filename or "image").replace("\\", "/").rsplit("/", 1)[-1][:255],
                              source_format=source_format, upload_width=upload_width, upload_height=upload_height,
                              oriented_width=oriented_size[0], oriented_height=oriented_size[1], width=width, height=height,
                              exif_orientation=orientation, scale_x=width / oriented_size[0], scale_y=height / oriented_size[1],
                              byte_size=image_path.stat().st_size, sha256=file_sha256(image_path))
                with metadata_path.open("x", encoding="utf-8") as output:
                    output.write(canonical(record))
                published = True
                return record, consumed
            except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
                error = ValueError("Invalid image")
                error.bytes_read = consumed
                raise error from exc
            except OSError as exc:
                # Pillow reports malformed/truncated image content as OSError
                # without errno. Real filesystem failures must remain server errors.
                if decoding and exc.errno is None:
                    error = ValueError("Invalid image")
                    error.bytes_read = consumed
                    raise error from exc
                exc.bytes_read = consumed
                raise
            except Exception as exc:
                exc.bytes_read = consumed
                raise
            finally:
                incoming.unlink(missing_ok=True)
                if not published:
                    image_path.unlink(missing_ok=True)
                    metadata_path.unlink(missing_ok=True)

    def get(self, owner, upload):
        metadata = self._path(upload, ".json")
        try:
            if not stat.S_ISREG(metadata.stat().st_mode):
                raise UploadNotFound("Upload not found")
            with metadata.open("rb") as stream:
                content = stream.read(MAX_METADATA_BYTES + 1)
            if len(content) > MAX_METADATA_BYTES:
                raise UploadNotFound("Upload unavailable")
            record = json.loads(content.decode("utf-8"))
            if not isinstance(record, dict) or record.get("owner_id") != owner or record.get("upload_id") != upload:
                raise UploadNotFound("Upload not found")
            if (not isinstance(record.get("original_name"), str) or
                    any(type(record.get(key)) is not int or record[key] <= 0
                        for key in ("original_bytes", "byte_size", "width", "height"))):
                raise UploadNotFound("Upload unavailable")
            image = self._path(upload, ".png")
            info = image.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size != record["byte_size"] or file_sha256(image) != record.get("sha256"):
                raise UploadNotFound("Upload unavailable")
        except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise UploadNotFound("Upload unavailable") from exc
        return record

    def image_path(self, upload):
        return self._path(upload, ".png")

    def cleanup(self, referenced):
        """Host startup only; active accepted tasks pin their temporary inputs."""
        logger = logging.getLogger(__name__)
        try:
            folder = safe_managed_path(self.root, ".api-uploads")
            if not folder.is_dir():
                return
            candidates = list(folder.glob("*.json"))
        except (OSError, ValueError):
            logger.warning("Temporary upload cleanup unavailable; cache retained")
            return
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        for metadata in candidates:
            upload = metadata.stem
            if upload in referenced or not re.fullmatch(r"[a-f0-9]{32}", upload):
                continue
            try:
                path = self._path(upload, ".json")
                if path.stat().st_size > MAX_METADATA_BYTES:
                    continue
                stamp = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["created_at"])
                if stamp.tzinfo is not None and stamp < cutoff:
                    self._path(upload, ".png").unlink(missing_ok=True)
                    path.unlink(missing_ok=True)
            except (KeyError, ValueError, TypeError):
                continue
            except OSError:
                logger.warning("Could not remove an expired temporary upload; continuing startup")
