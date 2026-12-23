"""Recoverable visibility and edit fences, atomically stored with each chat."""
import os
from typing import Literal
from uuid import uuid4
from pydantic import Field

from ..schemas.common import Contract, UtcTime
from ..schemas.conversations import ConversationLifecycleRequest, LegacyConversationLifecycleRequest
from ..schemas.conversations import LegacyConversationDetail, LegacyConversationLifecycleChanged
from ..review_store import canonical, digest, now, ReviewNotFound
from ..conversation_store import MAX_CONVERSATION_FILE_BYTES
from ..upload_store import safe_managed_path
from ..workspace_maintenance import persistence_guard


class LifecycleReceipt(Contract):
    source_record_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    state: Literal["active", "trashed"]
    revision: int = Field(ge=1, strict=True)


class LifecycleRecord(Contract):
    state: Literal["active", "trashed"] = "active"
    revision: int = Field(default=0, ge=0, strict=True)
    updated_at: UtcTime | None = None
    receipts: dict[str, LifecycleReceipt] = Field(default_factory=dict)


def lifecycle(payload, *, legacy=False):
    record = LifecycleRecord.model_validate(payload.get("api_lifecycle" if legacy else "lifecycle", {}))
    if ((record.revision == 0 and (record.state != "active" or record.updated_at is not None or record.receipts))
            or (record.revision > 0 and record.updated_at is None)):
        raise ValueError("Invalid conversation lifecycle version")
    for identity, receipt in record.receipts.items():
        if len(identity) != 64 or any(char not in "0123456789abcdef" for char in identity) or receipt.revision > record.revision:
            raise ValueError("Invalid conversation lifecycle receipt")
    return record.model_dump(mode="json")


def public_lifecycle(payload, *, legacy=False):
    record = lifecycle(payload, legacy=legacy)
    return dict(lifecycle_state=record["state"], lifecycle_revision=record["revision"], lifecycle_updated_at=record["updated_at"])


def require_active(payload, *, legacy=False):
    if lifecycle(payload, legacy=legacy)["state"] != "active":
        from .versioned_conversations import ConversationConflict
        raise ConversationConflict("conversation_recycled")


def _request(owner, session, source, body, key):
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ValueError("Invalid lifecycle request identity")
    return digest(dict(owner=owner, session=session, source=source, action="chat-lifecycle", key=key)), digest(body.model_dump(mode="json"))


def _replayed(record, identity, request_hash, source):
    from .versioned_conversations import ConversationConflict
    previous = record["receipts"].get(identity)
    if previous is None:
        return False
    if previous["request_sha256"] != request_hash or previous["source_record_key"] != source:
        raise ConversationConflict("idempotency_conflict")
    if previous["revision"] != record["revision"] or previous["state"] != record["state"]:
        raise ConversationConflict("revision_conflict")
    return True


def _updated(record, identity, request_hash, source, trashed):
    state, revision, stamp = "trashed" if trashed else "active", record["revision"] + 1, now()
    record.update(state=state, revision=revision, updated_at=stamp)
    record["receipts"][identity] = dict(source_record_key=source, request_sha256=request_hash, state=state, revision=revision)
    return record


def change_conversation(store, owner, session, source, request, key):
    from .versioned_conversations import ConversationConflict
    from .chat_contract import chat_busy
    request = ConversationLifecycleRequest.model_validate(request.model_dump())
    identity, request_hash = _request(owner, session, source, request, key)
    with persistence_guard(write=True), store.reviews.connection() as connection:
        payload = store._read(owner, source)
        record = lifecycle(payload)
        if _replayed(record, identity, request_hash, source):
            return store._response(connection, owner, payload)
        if payload["revision"] != request.expected_revision or record["revision"] != request.expected_lifecycle_revision:
            raise ConversationConflict("revision_conflict")
        if chat_busy(payload):
            raise ConversationConflict("conversation_in_progress")
        if (record["state"] == "trashed") == request.trashed:
            return store._response(connection, owner, payload)
        payload["lifecycle"] = _updated(record, identity, request_hash, source, request.trashed)
        payload.update(revision=payload["revision"] + 1, updated_at=record["updated_at"])
        result = store._response(connection, owner, payload)
        store._publish(source, payload)
        return result


def change_legacy(store, owner, session, patient, source, request, key):
    from .versioned_conversations import ConversationConflict
    request = LegacyConversationLifecycleRequest.model_validate(request.model_dump())
    identity, request_hash = _request(owner, session, source, request, key)
    with persistence_guard(write=True):
        for summary, messages, path, payload, source_data in store._sources(owner, patient):
            record = lifecycle(payload, legacy=True)
            if _replayed(record, identity, request_hash, source):
                return LegacyConversationLifecycleChanged(source_record_key=source,
                    conversation=LegacyConversationDetail(**summary.model_dump(), messages=messages))
            if summary.record_key != source:
                continue
            if record["revision"] != request.expected_lifecycle_revision:
                raise ConversationConflict("revision_conflict")
            if (record["state"] == "trashed") == request.trashed:
                return LegacyConversationLifecycleChanged(source_record_key=source,
                    conversation=LegacyConversationDetail(**summary.model_dump(), messages=messages))
            payload["api_lifecycle"] = _updated(record, identity, request_hash, source, request.trashed)
            data = canonical(payload).encode("utf-8")
            if len(data) > MAX_CONVERSATION_FILE_BYTES:
                raise ValueError("Legacy conversation exceeds storage limit")
            changed, messages, _ = store._projection(path.name, data, patient)
            result = LegacyConversationLifecycleChanged(source_record_key=source,
                conversation=LegacyConversationDetail(**changed.model_dump(), messages=messages))
            pending = safe_managed_path(store.root, f"conversations/.{uuid4().hex}.pending")
            try:
                with pending.open("xb") as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                with path.open("rb") as current:
                    if current.read(MAX_CONVERSATION_FILE_BYTES + 1) != source_data:
                        raise ConversationConflict("revision_conflict")
                os.replace(pending, path)
            finally:
                pending.unlink(missing_ok=True)
            return result
    raise ReviewNotFound("Legacy conversation changed or no longer exists")
