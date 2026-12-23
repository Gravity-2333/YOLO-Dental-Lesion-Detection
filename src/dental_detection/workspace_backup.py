from __future__ import annotations

from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import sqlite3
import stat
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from . import settings_store
from .config import APP_VERSION
from .model_files import SUPPORTED_MODEL_SUFFIXES, SUPPORTED_MODEL_DIR_SUFFIXES
from .exporters import WINDOWS_RESERVED_NAMES
from .settings_store import APP_DATA_DIR_NAMES, AiSettings
from .workspace_maintenance import mark_restart_required, persistence_guard, require_idle
from .workspace_store import SCHEMA_VERSION, WorkspaceStore
from .review_schema import REVIEW_SCHEMA_VERSION
from .case_publication import CASE_SCHEMA_VERSION, CASE_TABLES
from .legacy_source_schema import SOURCE_SCHEMA_VERSION, SOURCE_TABLES
from .task_schema import TASK_SCHEMA_VERSION, TASK_TABLES
from .report_schema import REPORT_SCHEMA_VERSION, REPORT_TABLES
from .advice_schema import ADVICE_SCHEMA_VERSION, ADVICE_TABLES
from .draft_trash_schema import DRAFT_TRASH_SCHEMA_VERSION, DRAFT_TRASH_TABLES

from .case_trash_schema import CASE_TRASH_SCHEMA_VERSION, CASE_TRASH_TABLES
from .report_trash_schema import REPORT_TRASH_SCHEMA_VERSION, REPORT_TRASH_TABLES
from .history_trash_schema import HISTORY_TRASH_SCHEMA_VERSION, HISTORY_TRASH_TABLES
from .batch_report_schema import BATCH_REPORT_SCHEMA_VERSION, BATCH_REPORT_TABLES
from .workspace_preferences import PREFERENCE_FIELDS, validated_preferences

BACKUP_VERSION = 1
BACKUP_FORMAT = "yolo-dental-workspace"
DATABASE_KEY = "workspace/workspace.sqlite3"
MAX_FILES = 20000
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024 * 1024
MAX_METADATA_BYTES = 8 * 1024 * 1024
REPORT_PATH_FIELDS = ("report_path", "word_report_path", "zip_report_path")
TABLE_NAMES = ("users", "patients", "detection_tasks", "image_assets", "report_assets")
REVIEW_TABLE_NAMES = ("raw_results", "review_revisions", "review_drafts")


class BackupError(ValueError):
    pass


class BackupSpaceError(BackupError):
    pass


class RestoreTargetOccupiedError(BackupError):
    pass


def is_workspace_disk_full(exc: Exception) -> bool:
    if isinstance(exc, OSError):
        return exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112)
    # Python 3.10 does not expose SQLite result codes on its exceptions.
    return isinstance(exc, sqlite3.OperationalError) and str(exc) == "database or disk is full"


def file_digest(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_key(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise BackupError("备份包含无效文件路径。")
    parts = value.split("/")
    if any(not part or part in {".", ".."} or len(part) > 240 or part.rstrip(" .") != part
           or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
           or part.split(".")[0].upper() in WINDOWS_RESERVED_NAMES for part in parts):
        raise BackupError("备份包含不安全或不兼容的文件路径。")
    if PurePosixPath(value).is_absolute():
        raise BackupError("备份不能使用绝对文件路径。")
    return value


def _is_link(path: Path) -> bool:
    info = path.lstat()
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _model_key(key: str) -> bool:
    parts = PurePosixPath(key).parts
    return (PurePosixPath(parts[-1]).suffix.lower() in SUPPORTED_MODEL_SUFFIXES
            or any(PurePosixPath(part).suffix.lower() in SUPPORTED_MODEL_DIR_SUFFIXES for part in parts))


def _managed_files(root: Path) -> dict[str, Path]:
    files = {}
    for name in APP_DATA_DIR_NAMES:
        folder = root / name
        if not folder.exists():
            continue
        if _is_link(folder) or not folder.is_dir():
            raise BackupError("业务目录包含链接或无效目录，无法创建安全备份。")
        for parent, directories, names in os.walk(folder, followlinks=False):
            base = Path(parent)
            for child in directories:
                if _is_link(base / child):
                    raise BackupError("业务目录中存在链接，请先移除链接后备份。")
            directories[:] = [child for child in directories if not child.startswith(".")
                              and Path(child).suffix.lower() not in SUPPORTED_MODEL_DIR_SUFFIXES]
            for child in names:
                path = base / child
                if _is_link(path) or not path.is_file():
                    raise BackupError("业务文件中存在链接或特殊文件。")
                key = _safe_key(path.relative_to(root).as_posix())
                if (child.startswith(".") or child.endswith(".tmp") or _model_key(key) or key == DATABASE_KEY
                        or key in {DATABASE_KEY + suffix for suffix in ("-wal", "-shm", "-journal")}
                        or child.startswith("yolo_workspace_backup_")):
                    continue
                if len(files) >= MAX_FILES or path.stat().st_size > MAX_FILE_BYTES:
                    raise BackupError("工作区超过当前备份的文件数量或单文件大小限制。")
                files[key] = path
    return files


def _file_state(files: dict[str, Path]) -> dict[str, tuple[int, int]]:
    return {key: (path.stat().st_size, path.stat().st_mtime_ns) for key, path in files.items()}


def _database_state(database: Path) -> dict[str, tuple[int, int]]:
    return _file_state({suffix: path for suffix in ("", "-wal", "-journal")
                        if (path := Path(str(database) + suffix)).exists()})


def _json_file(path: Path):
    if path.stat().st_size > MAX_METADATA_BYTES:
        raise BackupError("备份中的结构化文件过大。")
    return json.loads(path.read_text(encoding="utf-8"))


def _database_details(root: Path) -> dict:
    database = root / DATABASE_KEY
    if not database.is_file() or database.stat().st_size > MAX_FILE_BYTES:
        raise BackupError("备份缺少有效工作区数据库。")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        connection.execute("PRAGMA trusted_schema = OFF")
        if connection.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok":
            raise BackupError("工作区数据库完整性校验失败。")
        objects = connection.execute("SELECT type,name,sql FROM sqlite_master").fetchall()
        if any(kind in {"trigger", "view"} or "virtual table" in (sql or "").lower()
               for kind, _, sql in objects):
            raise BackupError("备份数据库包含不受支持的数据库对象。")
        tables = {name for kind, name, _ in objects if kind == "table"}
        if not set((*TABLE_NAMES, "schema_migrations")).issubset(tables):
            raise BackupError("工作区数据库结构不完整。")
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations")]
        if not versions or any(type(version) is not int for version in versions):
            raise BackupError("工作区数据库版本无效。")
        version = max(versions)
        if version not in range(1, BATCH_REPORT_SCHEMA_VERSION + 1) or set(versions) != set(range(1, version + 1)):
            raise BackupError("该数据库版本不受当前程序支持。")
        counted_tables = TABLE_NAMES + (REVIEW_TABLE_NAMES if version >= REVIEW_SCHEMA_VERSION else ())
        if version >= CASE_SCHEMA_VERSION:
            counted_tables += CASE_TABLES
        if version >= SOURCE_SCHEMA_VERSION:
            counted_tables += SOURCE_TABLES
        if version >= TASK_SCHEMA_VERSION:
            counted_tables += TASK_TABLES
        if version >= REPORT_SCHEMA_VERSION:
            counted_tables += REPORT_TABLES
        if version >= ADVICE_SCHEMA_VERSION:
            counted_tables += ADVICE_TABLES
        if version >= DRAFT_TRASH_SCHEMA_VERSION:
            counted_tables += DRAFT_TRASH_TABLES
        if version >= CASE_TRASH_SCHEMA_VERSION:
            counted_tables += CASE_TRASH_TABLES
        if version >= REPORT_TRASH_SCHEMA_VERSION:
            counted_tables += REPORT_TRASH_TABLES
        if version >= HISTORY_TRASH_SCHEMA_VERSION:
            counted_tables += HISTORY_TRASH_TABLES
        if version >= BATCH_REPORT_SCHEMA_VERSION:
            counted_tables += BATCH_REPORT_TABLES
        if not set(counted_tables).issubset(tables):
            raise BackupError("工作区复核数据库结构不完整。")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise BackupError("工作区数据库关联校验失败。")
        if version >= CASE_TRASH_SCHEMA_VERSION:
            if connection.execute("""SELECT 1 FROM case_lifecycle l
                LEFT JOIN saved_cases c ON c.case_id=l.saved_case_id
                LEFT JOIN legacy_case_sources s ON s.source_id=l.source_id
                WHERE (l.saved_case_id IS NOT NULL AND (c.case_id IS NULL OR c.owner_user_id!=l.owner_user_id))
                   OR (l.source_id IS NOT NULL AND (s.source_id IS NULL OR s.owner_user_id!=l.owner_user_id)) LIMIT 1""").fetchone():
                raise BackupError("病例回收记录归属不一致。")
        if version >= REPORT_TRASH_SCHEMA_VERSION:
            if connection.execute("""SELECT 1 FROM report_lifecycle l
                LEFT JOIN report_jobs j ON j.id=l.job_id
                LEFT JOIN report_assets a ON a.id=l.legacy_asset_id
                WHERE (l.job_id IS NOT NULL AND (j.id IS NULL OR j.owner_user_id!=l.owner_user_id
                       OR j.status IN ('queued','running')))
                   OR (l.legacy_asset_id IS NOT NULL AND (a.id IS NULL OR a.owner_user_id!=l.owner_user_id
                       OR EXISTS(SELECT 1 FROM report_jobs v WHERE v.id=a.id OR v.asset_id=a.id))) LIMIT 1""").fetchone():
                raise BackupError("报告回收记录归属或运行状态不一致。")
        if version >= HISTORY_TRASH_SCHEMA_VERSION:
            if connection.execute("""SELECT 1 FROM history_lifecycle l
                LEFT JOIN detection_tasks t ON t.id=l.task_id
                WHERE l.task_id IS NOT NULL AND (t.id IS NULL
                    OR t.owner_user_id!=l.owner_user_id
                    OR t.status NOT IN ('succeeded','partial','failed','cancelled','interrupted')) LIMIT 1""").fetchone():
                raise BackupError("历史回收记录归属或任务状态不一致。")
            legacy_keys = {row[0] for row in connection.execute(
                "SELECT legacy_key FROM history_lifecycle WHERE legacy_key IS NOT NULL")}
            if legacy_keys:
                from .upload_store import safe_managed_path
                from .services.legacy_history_queries import records, record_key
                with safe_managed_path(root, "history/检测历史.jsonl").open("rb") as stream:
                    for index, line, _ in records(stream):
                        legacy_keys.discard(record_key(index, line))
                if legacy_keys:
                    raise BackupError("旧历史回收引用对应的原始记录缺失或已变化。")
        if version >= TASK_SCHEMA_VERSION:
            from .services.task_redetection import validate_redetection_reference
            previous_factory = connection.row_factory
            connection.row_factory = sqlite3.Row
            try:
                for task, owner, patient, snapshot in connection.execute("""SELECT t.id,t.owner_user_id,t.patient_id,c.execution_snapshot_json
                        FROM detection_tasks t JOIN task_controls c ON c.task_id=t.id AND c.owner_user_id=t.owner_user_id"""):
                    try:
                        validate_redetection_reference(connection, owner, patient, task, json.loads(snapshot))
                    except (ValueError, KeyError, TypeError) as exc:
                        raise BackupError("重新检测来源引用无效。") from exc
            finally:
                connection.row_factory = previous_factory
        counts = {name: connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in counted_tables}
        for key, digest, size in connection.execute("SELECT storage_key,sha256,byte_size FROM image_assets"):
            key = _safe_key(key)
            path = root / key
            if key.split("/")[0] not in APP_DATA_DIR_NAMES or not path.is_file():
                raise BackupError("工作区包含缺失的影像资产，备份无法完整恢复。")
            if path.stat().st_size != size or file_digest(path) != digest:
                raise BackupError("影像资产与数据库摘要不一致。")
        for (key,) in connection.execute("SELECT storage_key FROM report_assets"):
            if _safe_key(key).split("/")[0] not in APP_DATA_DIR_NAMES:
                raise BackupError("报告资产的相对存储路径无效。")
        if version >= REPORT_SCHEMA_VERSION:
            for key, checksum, size, owner, patient, task, asset_owner, asset_patient, asset_task in connection.execute("""
                SELECT a.storage_key,j.file_sha256,j.byte_size,j.owner_user_id,j.patient_id,j.task_id,
                       a.owner_user_id,a.patient_id,a.task_id FROM report_jobs j
                JOIN report_assets a ON a.id=j.asset_id WHERE j.status='succeeded'"""):
                path = root / _safe_key(key)
                if ((owner, patient, task) != (asset_owner, asset_patient, asset_task)
                        or not path.is_file() or path.stat().st_size != size or file_digest(path) != checksum):
                    raise BackupError("版本报告与数据库归属或摘要不一致。")
        if version >= BATCH_REPORT_SCHEMA_VERSION:
            from .services.batch_report_integrity import validate_batch_reports
            try:
                validate_batch_reports(connection, root)
            except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
                raise BackupError("批量报告版本、引用或文件摘要校验失败。") from exc
        from .detection_preferences import PREFERENCES_KEY, MAX_PREFERENCES_BYTES, validate_document
        preference_path = root / PREFERENCES_KEY
        if preference_path.exists():
            try:
                if preference_path.stat().st_size > MAX_PREFERENCES_BYTES:
                    raise ValueError("Detection preferences too large")
                validate_document(connection, _json_file(preference_path))
            except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
                raise BackupError("检测偏好或版本回执校验失败。") from exc
            counts["detection_preferences"] = 1
        versioned_conversations = 0
        folder = root / "conversations/versioned"
        if folder.is_dir():
            from .services.versioned_conversations import validate_context_reference
            from .conversation_store import MAX_CONVERSATION_FILE_BYTES
            original_factory = connection.row_factory
            connection.row_factory = sqlite3.Row
            try:
                for path in folder.glob("*.json"):
                    if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                        continue
                    if path.stat().st_size > MAX_CONVERSATION_FILE_BYTES:
                        raise BackupError("版本对话文件超过允许大小。")
                    payload = _json_file(path)
                    if payload.get("conversation_id") != path.stem:
                        raise BackupError("版本对话身份与文件不一致。")
                    validate_context_reference(connection, payload)
                    versioned_conversations += 1
            except (ValueError, KeyError, TypeError, sqlite3.Error) as exc:
                raise BackupError("版本对话或结果引用校验失败。") from exc
            finally:
                connection.row_factory = original_factory
    counts["cases"] = sum(1 for _ in (root / "cases").glob("case_*.json"))
    counts["conversations"] = sum(1 for _ in (root / "conversations").glob("dental_chat*.json"))
    if versioned_conversations:
        counts["conversations"] += versioned_conversations
        counts["versioned_conversations"] = versioned_conversations
    counts["history"] = 0
    for path in (root / "history").glob("*.jsonl"):
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    if not isinstance(json.loads(line), dict):
                        raise BackupError("检测历史记录格式无效。")
                    counts["history"] += 1
    for folder, pattern in (("cases", "case_*.json"), ("cases_trash", "case_*.json"),
                            ("conversations", "dental_chat*.json")):
        for path in (root / folder).glob(pattern):
            payload = _json_file(path)
            if not isinstance(payload, dict):
                raise BackupError("病例或对话记录格式无效。")
            if folder == "conversations":
                from .services.conversation_lifecycle import lifecycle
                try:
                    lifecycle(payload, legacy=True)
                except ValueError as exc:
                    raise BackupError("对话回收状态无效。") from exc
    return {"database_version": version, "counts": counts}


def _validated_preferences(values: dict) -> dict:
    try:
        return validated_preferences(values)
    except ValueError as exc:
        raise BackupError(str(exc)) from exc


def _preferences(settings: AiSettings) -> dict:
    return _validated_preferences({key: getattr(settings, key) for key in PREFERENCE_FIELDS})


def create_workspace_backup(storage_dir: str, *, settings: AiSettings | None = None, purpose: str = "manual") -> Path:
    with persistence_guard(write=True):
        require_idle()
        root = Path(storage_dir).expanduser().resolve()
        if not root.is_dir() or _is_link(root):
            raise BackupError("当前工作区目录不可用。")
        settings = settings or settings_store.load_settings()
        output_dir = root / "backups"
        if output_dir.exists() and (_is_link(output_dir) or not output_dir.is_dir()):
            raise BackupError("备份输出目录不能是链接或文件。")
        output_dir.mkdir(exist_ok=True)
        database = root / DATABASE_KEY
        if not database.is_file() or _is_link(database) or _is_link(database.parent):
            raise BackupError("当前工作区数据库不可用。")
        # Staged data, an uncompressible archive and verification coexist on this volume.
        # Include WAL bytes since the SQLite backup can fold them into the snapshot.
        payload_bytes = sum(path.stat().st_size for path in _managed_files(root).values())
        payload_bytes += sum(Path(str(database) + suffix).stat().st_size
                             for suffix in ("", "-wal") if Path(str(database) + suffix).exists())
        required_bytes = payload_bytes * 3 + 64 * 1024 * 1024
        if shutil.disk_usage(output_dir).free < required_bytes:
            raise BackupSpaceError("磁盘可用空间不足，无法同时容纳备份快照、数据包和完整性校验文件。请释放空间后重试。")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = output_dir / f"yolo_workspace_backup_{stamp}.zip"
        with TemporaryDirectory(prefix=".backup-", dir=output_dir) as temporary:
            staging = Path(temporary)
            data = staging / "data"
            data.mkdir()
            snapshot_database = data / DATABASE_KEY
            snapshot_database.parent.mkdir()
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
                source.execute("SELECT version FROM schema_migrations").fetchall()
                data_version = source.execute("PRAGMA data_version").fetchone()[0]
                db_state = _database_state(database)
                with closing(sqlite3.connect(snapshot_database)) as destination:
                    source.backup(destination)
                files = _managed_files(root)
                before = _file_state(files)
                total = snapshot_database.stat().st_size
                for key, path in files.items():
                    total += path.stat().st_size
                    if total > MAX_TOTAL_BYTES:
                        raise BackupError("工作区超过当前备份的总大小限制。")
                    destination = data / key
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, destination)
                if (before != _file_state(_managed_files(root)) or db_state != _database_state(database)
                        or data_version != source.execute("PRAGMA data_version").fetchone()[0]):
                    raise BackupError("备份期间检测到外部数据变更，请关闭其他写入程序后重试。")
            details = _database_details(data)
            preferences = staging / "preferences.json"
            preferences.write_text(json.dumps(_preferences(settings), ensure_ascii=False, indent=2), encoding="utf-8")
            payload_files = {path.relative_to(staging).as_posix(): path for path in data.rglob("*") if path.is_file()}
            payload_files["preferences.json"] = preferences
            manifest = {"format": BACKUP_FORMAT, "backup_version": BACKUP_VERSION,
                        "app_version": APP_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
                        "source_root": str(root), "purpose": purpose, "contains_api_key": False,
                        **details, "files": {key: {"size": path.stat().st_size, "sha256": file_digest(path)}
                                            for key, path in sorted(payload_files.items())}}
            archive_path = staging / "package.zip"
            with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                for key, path in sorted(payload_files.items()):
                    archive.write(path, key)
            _inspect_backup(archive_path, staging / "verification")
            archive_path.replace(target)
        return target


def _inspect_backup(archive_path: Path, staging: Path) -> dict:
    before_digest = file_digest(archive_path)
    with ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES + 3:
            raise BackupError("备份包含过多文件。")
        names = [_safe_key(entry.filename) for entry in entries]
        if len({name.casefold() for name in names}) != len(names):
            raise BackupError("备份包含重复或大小写冲突路径。")
        if any(entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1
               or entry.file_size > MAX_FILE_BYTES or entry.file_size / max(1, entry.compress_size) > 1000
               for entry in entries):
            raise BackupError("备份包含不支持的链接、加密文件或超限文件。")
        unpacked_bytes = sum(entry.file_size for entry in entries)
        if unpacked_bytes > MAX_TOTAL_BYTES:
            raise BackupError("备份解压后的总大小超限。")
        if "manifest.json" not in names or archive.getinfo("manifest.json").file_size > MAX_METADATA_BYTES:
            raise BackupError("备份缺少有效清单。")
        manifest = json.loads(archive.read("manifest.json"))
        if (not isinstance(manifest, dict) or manifest.get("format") != BACKUP_FORMAT
                or type(manifest.get("backup_version")) is not int or manifest["backup_version"] != BACKUP_VERSION
                or manifest.get("contains_api_key") is not False):
            raise BackupError("备份格式、版本或隐私标记不受支持。")
        if (not isinstance(manifest.get("app_version"), str) or not manifest["app_version"]
                or not isinstance(manifest.get("source_root"), str) or len(manifest["source_root"]) > 1024
                or not (PureWindowsPath(manifest["source_root"]).is_absolute()
                        or PurePosixPath(manifest["source_root"]).is_absolute())):
            raise BackupError("备份来源信息无效。")
        datetime.fromisoformat(manifest.get("created_at", ""))
        files = manifest.get("files")
        if not isinstance(files, dict) or set(files) != set(names) - {"manifest.json"}:
            raise BackupError("备份清单与实际文件不一致。")
        if "data/" + DATABASE_KEY not in files or "preferences.json" not in files:
            raise BackupError("备份缺少数据库或普通设置。")
        if shutil.disk_usage(staging.parent).free < unpacked_bytes:
            raise BackupSpaceError("备份解包所用磁盘空间不足，请释放空间后重试。")
        for key, record in files.items():
            _safe_key(key)
            if key != "preferences.json" and (not key.startswith("data/")
                    or key.split("/")[1] not in APP_DATA_DIR_NAMES or _model_key(key)
                    or key in {"data/" + DATABASE_KEY + suffix for suffix in ("-wal", "-shm", "-journal")}):
                raise BackupError("备份包含业务范围外的文件。")
            if (not isinstance(record, dict) or type(record.get("size")) is not int
                    or record["size"] != archive.getinfo(key).file_size
                    or not isinstance(record.get("sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
                raise BackupError("备份文件摘要清单无效。")
            destination = staging / key
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            written = 0
            with archive.open(key) as source, destination.open("xb") as output:
                while chunk := source.read(1024 * 1024):
                    written += len(chunk)
                    if written > record["size"]:
                        raise BackupError("备份文件实际大小超出清单。")
                    digest.update(chunk)
                    output.write(chunk)
            if written != record["size"] or digest.hexdigest() != record["sha256"]:
                raise BackupError("备份文件完整性校验失败，未恢复任何数据。")
    preferences = _validated_preferences(_json_file(staging / "preferences.json"))
    details = _database_details(staging / "data")
    counts = manifest.get("counts")
    if (type(manifest.get("database_version")) is not int or not isinstance(counts, dict)
            or any(type(value) is not int or value < 0 for value in counts.values())
            or manifest["database_version"] != details["database_version"] or counts != details["counts"]):
        raise BackupError("备份数据库版本或数量与清单不一致。")
    if file_digest(archive_path) != before_digest:
        raise BackupError("备份文件在校验期间发生变化，请重新选择。")
    return {"manifest": manifest, "preferences": preferences, "sha256": before_digest}


@contextmanager
def _validated_archive(path: str | Path, *, parent: Path | None = None):
    archive_path = Path(path).expanduser().resolve()
    try:
        if not archive_path.is_file() or archive_path.stat().st_size > MAX_TOTAL_BYTES:
            raise BackupError("请选择大小有效的备份 ZIP 文件。")
        with TemporaryDirectory(prefix=".dental-restore-", dir=parent) as temporary:
            staging = Path(temporary)
            yield staging, _inspect_backup(archive_path, staging)
    except BackupError:
        raise
    except (BadZipFile, sqlite3.Error, ValueError, KeyError, TypeError, OSError) as exc:
        if is_workspace_disk_full(exc):
            raise BackupSpaceError("备份校验或恢复时磁盘空间不足，请释放空间后重试。") from exc
        raise BackupError("备份文件损坏或结构无效，未恢复任何数据。") from exc


def inspect_workspace_backup(path: str | Path) -> dict:
    with _validated_archive(path) as (_, details):
        return details


def _relative_report(value: str, source_root: str) -> str:
    windows = PureWindowsPath(source_root).is_absolute()
    cls = PureWindowsPath if windows else PurePosixPath
    try:
        relative = cls(value).relative_to(cls(source_root)).as_posix()
    except ValueError:
        return value
    try:
        key = _safe_key(relative)
    except BackupError:
        return value
    return key if key.split("/")[0] in {"reports", "exports"} else value


def _normalize_legacy_reports(root: Path, source_root: str) -> None:
    for folder in ("cases", "cases_trash", "history"):
        for path in (root / folder).glob("*"):
            if path.suffix not in {".json", ".jsonl"} or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            records = [json.loads(line) for line in text.splitlines() if line.strip()] if path.suffix == ".jsonl" else [_json_file(path)]
            changed = False
            for record in records:
                if not isinstance(record, dict):
                    continue
                for key in REPORT_PATH_FIELDS:
                    value = record.get(key)
                    if isinstance(value, str) and value:
                        relative = _relative_report(value, source_root)
                        if relative != value:
                            record[key] = relative
                            changed = True
            if changed:
                payload = "\n".join(json.dumps(row, ensure_ascii=False) for row in records) + "\n" if path.suffix == ".jsonl" else json.dumps(records[0], ensure_ascii=False, indent=2)
                path.write_text(payload, encoding="utf-8")


def restore_workspace_backup(archive_path: str | Path, target_dir: str | Path, current_dir: str,
                             *, expected_digest: str = "", activate: bool = False, settings: AiSettings | None = None,
                             _before_publish: Callable[[Path], None] | None = None) -> dict:
    with persistence_guard(write=True):
        current = Path(current_dir).expanduser().resolve()
        target = Path(target_dir).expanduser()
        if not target.is_absolute():
            raise BackupError("请填写新恢复目录的完整绝对路径。")
        target = target.resolve()
        if target.exists() or current == target or current in target.parents or target in current.parents:
            raise BackupError("请使用当前工作区之外、尚未创建的新目录；不会覆盖或合并现有目录。")
        if not target.parent.is_dir():
            raise BackupError("恢复目录的上级文件夹尚未创建。")
        with _validated_archive(archive_path, parent=target.parent) as (staging, details):
            if expected_digest and details["sha256"] != expected_digest:
                raise BackupError("备份已发生变化，请重新校验后确认恢复。")
            database_version = details["manifest"]["database_version"]
            if activate and database_version > SCHEMA_VERSION:
                raise BackupError("该备份含新版复核数据，仅支持恢复到新目录，旧界面不能激活。")
            settings = settings or settings_store.load_settings()
            if activate and Path(settings.storage_dir).expanduser().resolve() != current:
                raise BackupError("当前工作区已切换，请刷新页面并重新校验备份。")
            safety_backup = create_workspace_backup(str(current), settings=settings, purpose="before_restore")
            data = staging / "data"
            _normalize_legacy_reports(data, details["manifest"]["source_root"])
            if database_version <= SCHEMA_VERSION:
                WorkspaceStore(str(data)).initialize()
            restored_details = _database_details(data)
            if restored_details["counts"] != details["manifest"]["counts"]:
                raise BackupError("恢复后的数据数量不一致，已取消切换。")
            if _before_publish is not None:
                # Publish the upgrade guard with the staged directory, not after it becomes visible.
                _before_publish(data)
            try:
                if os.path.lexists(target):
                    raise FileExistsError(errno.EEXIST, "Restore target already exists")
                data.rename(target)
            except OSError as exc:
                if isinstance(exc, FileExistsError) or os.path.lexists(target):
                    raise RestoreTargetOccupiedError("恢复目录已被其他操作占用，请选择新的目录。") from exc
                raise
            if activate:
                restored_settings = replace(settings, storage_dir=str(target), **details["preferences"])
                try:
                    settings_store.save_settings(restored_settings, migrate_data=False)
                except Exception:
                    # Move only the directory just published by this operation back into staging.
                    if target.resolve() == target and not _is_link(target):
                        target.rename(staging / "data")
                    raise
                mark_restart_required(str(target))
            return {"target_dir": str(target), "safety_backup": str(safety_backup),
                    "counts": restored_details["counts"], "preferences": details["preferences"],
                    "restart_required": activate}
