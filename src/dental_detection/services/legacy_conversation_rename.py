"""Explicit legacy title writes, with content CAS and same-file retry receipts."""
import os
import re
from uuid import uuid4

from ..conversation_store import MAX_CONVERSATION_FILE_BYTES, _normalize_title
from ..review_store import ReviewConflict, ReviewNotFound, canonical, digest, now
from ..schemas.conversations import LegacyConversationRename, LegacyConversationDetail, LegacyConversationRenamed
from ..upload_store import safe_managed_path
from ..workspace_maintenance import persistence_guard
from .versioned_conversations import ConversationConflict
from .conversation_lifecycle import require_active


RECEIPTS = "api_rename_receipts"


def content_hash(payload):
    return digest({key: value for key, value in payload.items() if key not in {"title", "updated_at", RECEIPTS}})


def checked_receipts(payload):
    receipts = payload.get(RECEIPTS, {})
    if not isinstance(receipts, dict):
        raise ReviewConflict("Invalid legacy rename receipts")
    for identity, receipt in receipts.items():
        if (not re.fullmatch(r"[a-f0-9]{64}", str(identity)) or not isinstance(receipt, dict)
                or set(receipt) != {"source_record_key", "request_sha256", "content_sha256", "title"}
                or any(not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get(key, "")))
                    for key in ("source_record_key", "request_sha256", "content_sha256"))
                or not isinstance(receipt["title"], str) or not 1 <= len(receipt["title"]) <= 80):
            raise ReviewConflict("Invalid legacy rename receipt")
    return receipts


def rename_legacy(store, owner, session, patient, source_key, request, key):
    """Caller holds the editing lease; source_key is the expected content version."""
    request = LegacyConversationRename.model_validate(request.model_dump() if isinstance(request, LegacyConversationRename) else request)
    if not request.title.strip() or not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ValueError("Invalid legacy conversation rename")
    identity = digest(dict(owner=owner, session=session, action="legacy-rename", source=source_key, key=key))
    request_hash = digest(request.model_dump(mode="json"))
    with persistence_guard(write=True):
        for summary, messages, path, payload, source_data in store._sources(owner, patient):
            receipts = checked_receipts(payload)
            previous = receipts.get(identity)
            if previous is not None:
                require_active(payload, legacy=True)
                if previous["source_record_key"] != source_key or previous["request_sha256"] != request_hash:
                    raise ConversationConflict("idempotency_conflict")
                if summary.title != previous["title"] or content_hash(payload) != previous["content_sha256"]:
                    raise ConversationConflict("revision_conflict")
                return LegacyConversationRenamed(source_record_key=source_key,
                    conversation=LegacyConversationDetail(**summary.model_dump(), messages=messages))
            if summary.record_key != source_key:
                continue
            require_active(payload, legacy=True)
            title = _normalize_title(request.title)
            receipts[identity] = dict(source_record_key=source_key, request_sha256=request_hash,
                content_sha256=content_hash(payload), title=title)
            if title != summary.title:
                payload.update(title=title, updated_at=now())
            payload[RECEIPTS] = receipts
            data = canonical(payload).encode("utf-8")
            if len(data) > MAX_CONVERSATION_FILE_BYTES:
                raise ValueError("Legacy conversation exceeds storage limit")
            renamed, messages, _ = store._projection(path.name, data, patient)
            result = LegacyConversationRenamed(source_record_key=source_key,
                conversation=LegacyConversationDetail(**renamed.model_dump(), messages=messages))
            pending = safe_managed_path(store.root, f"conversations/.{uuid4().hex}.pending")
            try:
                with pending.open("xb") as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                # Also detect an external edit since the opaque key was checked.
                with path.open("rb") as current:
                    unchanged = current.read(MAX_CONVERSATION_FILE_BYTES + 1) == source_data
                if not unchanged:
                    raise ConversationConflict("revision_conflict")
                os.replace(pending, path)
            finally:
                pending.unlink(missing_ok=True)
            return result
    raise ReviewNotFound("Legacy conversation changed or no longer exists")
