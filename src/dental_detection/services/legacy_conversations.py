"""Patient-scoped projections of legacy chat JSON files; reads never rewrite."""
import hashlib
import json
import os
from operator import attrgetter
from pathlib import Path
import re
import stat

from ..conversation_store import (
    _CONVERSATION_NAME, _conversation_order_key, _patient_tag, _normalize_messages,
    _normalize_title, MAX_CONVERSATION_FILE_BYTES,
)
from ..personal_workspace import PERSONAL_PATIENT_ID
from ..review_store import ReviewStore, ReviewNotFound
from ..schemas.common import Page
from ..schemas.conversations import LegacyConversationSummary, LegacyConversationDetail
from ..upload_store import safe_managed_path
from .conversation_lifecycle import public_lifecycle


def _patient_files(folder, patient):
    expected_tag = _patient_tag(patient)
    for path in folder.iterdir():
        if not _CONVERSATION_NAME.fullmatch(path.name):
            continue
        marker = re.search(r"_p([0-9a-f]{16})_", path.name)
        tag = marker.group(1) if marker else ""
        if tag == expected_tag or (not tag and patient == PERSONAL_PATIENT_ID):
            yield path


def _last_modified(path):
    return path.lstat().st_mtime_ns, _conversation_order_key(path.name)


class LegacyConversations:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.store = ReviewStore(root)

    @staticmethod
    def _projection(name, data, patient):
        payload = json.loads(data.decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
            raise ValueError("Invalid legacy conversation content")
        if payload.get("patient_id", "") not in (patient, "", None):
            raise ValueError("Legacy conversation patient mismatch")
        messages = _normalize_messages(payload["messages"])
        key = hashlib.sha256(name.encode("utf-8") + b":" + data).hexdigest()
        summary = LegacyConversationSummary(record_key=key, patient_id=patient,
            title=_normalize_title(payload.get("title"), messages),
            created_at_text=str(payload.get("created_at") or ""),
            updated_at_text=str(payload.get("updated_at") or payload.get("created_at") or ""),
            **public_lifecycle(payload, legacy=True))
        return summary, messages, payload

    def _sources(self, owner, patient, *, newest_first=False):
        with self.store.connection() as connection:
            if connection.execute("SELECT 1 FROM patients WHERE id=? AND owner_user_id=?", (patient, owner)).fetchone() is None:
                raise ReviewNotFound("Patient not found")
            folder = safe_managed_path(self.root, "conversations")
            if not folder.exists():
                return
            order = _last_modified if newest_first else attrgetter("name")
            for candidate in sorted(_patient_files(folder, patient), key=order, reverse=True):
                path = safe_managed_path(self.root, f"conversations/{candidate.name}")
                descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(descriptor, "rb") as stream:
                    info, current = os.fstat(stream.fileno()), path.lstat()
                    if (not stat.S_ISREG(info.st_mode) or info.st_ino != current.st_ino or path.is_symlink()
                            or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        raise ValueError("Invalid legacy conversation file")
                    data = stream.read(MAX_CONVERSATION_FILE_BYTES + 1)
                if len(data) > MAX_CONVERSATION_FILE_BYTES:
                    raise ValueError("Legacy conversation too large")
                summary, messages, payload = self._projection(candidate.name, data, patient)
                yield summary, messages, path, payload, data

    def list(self, owner, patient, query, keyword="", trashed=False):
        if not isinstance(keyword, str) or len(keyword) > 200:
            raise ValueError("Invalid conversation search")
        needle = keyword.strip().casefold()
        start, total, items = (query.page - 1) * query.page_size, 0, []
        for summary, *_ in self._sources(owner, patient, newest_first=True):
            if (summary.lifecycle_state == "trashed") != trashed:
                continue
            if needle and needle not in summary.title.casefold():
                continue
            if start <= total < start + query.page_size:
                items.append(summary)
            total += 1
        return Page[LegacyConversationSummary](items=items, total=total, page=query.page, page_size=query.page_size)

    def detail(self, owner, patient, key):
        for summary, messages, *_ in self._sources(owner, patient):
            if summary.record_key == key:
                return LegacyConversationDetail(**summary.model_dump(), messages=messages)
        raise ReviewNotFound("Legacy conversation not found")
