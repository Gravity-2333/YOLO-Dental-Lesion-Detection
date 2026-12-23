"""Read legacy JSONL summaries without publishing snapshots or exposing paths."""
import hashlib
import json
import os
import stat
from pathlib import Path

from ..review_store import ReviewStore, ReviewNotFound
from ..schemas.common import Page, PageQuery
from ..schemas.history import LegacyHistorySummary, LegacyHistoryDetail, LegacyModelHistory, LegacyDetection
from ..upload_store import safe_managed_path
from ..workspace_backup import MAX_METADATA_BYTES


def text(value):
    return str(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def records(stream):
    index = 0
    while line := stream.readline(MAX_METADATA_BYTES + 1):
        if len(line) > MAX_METADATA_BYTES:
            raise ValueError("Legacy history entry too large")
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("Invalid legacy history entry")
        yield index, line, item
        index += 1


def record_key(index, line):
    return hashlib.sha256(str(index).encode() + b":" + line).hexdigest()


def detail_response(connection, root, owner, key, item):
    groups = item.get("model_results")
    if not isinstance(groups, list) or not groups:
        groups = [{"model": item.get("model"), "detections": item.get("detections", [])}]
    models = []
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Invalid legacy model group")
        rows = group.get("detections", [])
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Invalid legacy detections")
        models.append(LegacyModelHistory(model=text(group.get("model")), detections=[LegacyDetection(
            category=text(row.get("中文名称") or row.get("class") or row.get("类别") or row.get("label") or row.get("name")),
            confidence=text(row.get("confidence", row.get("置信度"))), level=text(row.get("关注等级")),
            explanation=text(row.get("置信度解释")), region=text(row.get("图像区域")),
            coordinates=[text(row.get(axis)) for axis in ("x1", "y1", "x2", "y2")]) for row in rows]))
    report_path = text(item.get("report_path"))
    report_ids = []
    if report_path and item.get("patient_id") and item.get("task_id"):
        try:
            candidate = Path(report_path)
            relative = candidate.relative_to(root).as_posix() if candidate.is_absolute() else candidate.as_posix()
            safe_managed_path(root, relative)
            report_ids = [row[0] for row in connection.execute("""SELECT id FROM report_assets
                WHERE owner_user_id=? AND patient_id=? AND task_id=? AND storage_key=? ORDER BY id""",
                (owner, text(item.get("patient_id")), text(item.get("task_id")), relative))]
        except (ValueError, OSError):
            pass
    return LegacyHistoryDetail(record_key=key, models=models, report_ids=report_ids,
        report_reference_present=bool(report_path), quality_text=text(item.get("quality_text")))


class LegacyHistoryQueries:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.store = ReviewStore(root)

    def list(self, owner, query: PageQuery, patient_reference="", trashed=False):
        return self._read(owner, query, patient_reference=patient_reference, trashed=trashed)

    def references(self, owner):
        return self._read(owner, PageQuery(), references=True)

    def detail(self, owner, key):
        return self._read(owner, PageQuery(), key)

    def _read(self, owner, query: PageQuery, key=None, patient_reference="", trashed=False, references=False):
        query = PageQuery.model_validate(query.model_dump())
        with self.store.connection() as connection:
            user = connection.execute("SELECT role,is_active FROM users WHERE id=?", (owner,)).fetchone()
            if user is None or user["role"] != "owner" or not user["is_active"]:
                raise ReviewNotFound("Workspace owner not found")
            path = safe_managed_path(self.root, "history/检测历史.jsonl")
            if not path.exists():
                if references:
                    return {}
                if key is not None:
                    raise ReviewNotFound("Legacy history not found")
                return Page[LegacyHistorySummary](items=[], page=query.page, page_size=query.page_size, total=0)
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(descriptor, "rb") as stream:
                info, current = os.fstat(stream.fileno()), path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_ino != current.st_ino or path.is_symlink() or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Invalid legacy history file")
                if references:
                    return {record_key(index, line): text(item.get("patient_id")) or "personal-self"
                            for index, line, item in records(stream)}
                if key is not None:
                    for index, line, item in records(stream):
                        if record_key(index, line) == key:
                            return detail_response(connection, self.root, owner, key, item)
                    raise ReviewNotFound("Legacy history changed or not found")
                recycled = set()
                if connection.execute("SELECT 1 FROM schema_migrations WHERE version=12").fetchone():
                    recycled = {row[0] for row in connection.execute(
                        "SELECT legacy_key FROM history_lifecycle WHERE owner_user_id=? AND state='trashed' AND legacy_key IS NOT NULL", (owner,))}
                def matches(index, line, item):
                    return ((not patient_reference or (text(item.get("patient_id")) or "personal-self") == patient_reference)
                            and (record_key(index, line) in recycled) == trashed)
                total = sum(1 for index, line, item in records(stream) if matches(index, line, item))
                start = max(0, total - query.page * query.page_size)
                end = max(0, total - (query.page - 1) * query.page_size)
                stream.seek(0)
                items = []
                matching_index = -1
                for index, line, item in records(stream):
                    if not matches(index, line, item):
                        continue
                    matching_index += 1
                    if not start <= matching_index < end:
                        continue
                    classes = item.get("classes", "")
                    if isinstance(classes, list):
                        classes = "、".join(text(value) for value in classes)
                    items.append(LegacyHistorySummary(
                        record_key=record_key(index, line),
                        legacy_id=text(item.get("id")), patient_reference=text(item.get("patient_id")) or "personal-self",
                        created_at_text=text(item.get("created_at")), image_name=text(item.get("display_name") or item.get("image_name")),
                        detection_count_text=text(item.get("detection_count")), classes_text=text(classes),
                        confidence_text=text(item.get("max_confidence")), level=text(item.get("level")),
                        model=text(item.get("model")), advice=text(item.get("advice"))))
                return Page[LegacyHistorySummary](items=list(reversed(items)), page=query.page, page_size=query.page_size, total=total)
