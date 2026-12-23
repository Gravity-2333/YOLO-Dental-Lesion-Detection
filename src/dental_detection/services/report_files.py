"""Authorized report handles, with strong integrity checks for versioned reports."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
from zipfile import is_zipfile

from .asset_queries import OpenAsset, AssetUnavailable
from ..report_store import ReportConflict
from ..review_store import ReviewNotFound
from ..upload_store import safe_managed_path

REPORT_MEDIA = {"zip": "application/zip", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "png": "image/png"}


class ReportFiles:
    def __init__(self, store):
        self.store = store

    def open(self, owner, report):
        with self.store.connection() as connection:
            job = connection.execute("SELECT * FROM report_jobs WHERE id=? AND owner_user_id=?", (report, owner)).fetchone()
            from .batch_report_execution import available
            if job is None and available(connection):
                job = connection.execute("SELECT * FROM batch_report_jobs WHERE (id=? OR asset_id=?) AND owner_user_id=?",
                                         (report, report, owner)).fetchone()
            if job and job["status"] != "succeeded":
                raise ReportConflict("report_state_conflict")
            asset = connection.execute("SELECT * FROM report_assets WHERE id=? AND owner_user_id=?",
                                       (job["asset_id"] if job else report, owner)).fetchone()
            if asset is None:
                raise ReviewNotFound("Report not found")
            if job and (asset["patient_id"], asset["task_id"], asset["report_format"]) != (job["patient_id"], job["task_id"], job["report_format"]):
                raise AssetUnavailable("Report context mismatch")
            key, kind = asset["storage_key"], asset["report_format"]
            if kind not in REPORT_MEDIA or not PurePosixPath(key).parts or PurePosixPath(key).parts[0] not in {"reports", "exports"} or any(
                    part in {".", ".."} for part in key.split("/")) or "\\" in key or ":" in key:
                raise AssetUnavailable("Invalid report key")
            stream = None
            try:
                path = safe_managed_path(self.store.root, key)
                descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
                stream = os.fdopen(descriptor, "rb")
                info, current = os.fstat(stream.fileno()), path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_ino != current.st_ino or path.is_symlink() or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise AssetUnavailable("Invalid report file")
                checksum = hashlib.sha256()
                while chunk := stream.read(1024 * 1024):
                    checksum.update(chunk)
                checksum = checksum.hexdigest()
                if job and (info.st_size != job["byte_size"] or checksum != job["file_sha256"]):
                    raise AssetUnavailable("Report digest mismatch")
                stream.seek(0)
                if kind in {"zip", "docx"} and not is_zipfile(stream) or kind == "png" and stream.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise AssetUnavailable("Report format mismatch")
                stream.seek(0)
                result = OpenAsset(stream, REPORT_MEDIA[kind], f"{report}.{kind}", info.st_size, checksum)
                stream = None
                return result
            except (OSError, ValueError) as exc:
                raise AssetUnavailable("Report unavailable") from exc
            finally:
                if stream is not None:
                    stream.close()
