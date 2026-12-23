"""Create a new conversation from an authorized stored message prefix."""
from copy import deepcopy

from ..conversation_store import _normalize_title
from ..review_store import digest, now
from ..schemas.conversations import ConversationBranch
from ..workspace_maintenance import persistence_guard
from .chat_contract import chat_busy
from .versioned_conversations import ConversationConflict, validate_context_reference
from .conversation_lifecycle import require_active


def branch_conversation(store, owner, session, source_id, request, key):
    request = ConversationBranch.model_validate(request.model_dump() if isinstance(request, ConversationBranch) else request)
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ValueError("Invalid branch request identity")
    identity = digest(dict(owner=owner, session=session, source=source_id, action="branch", key=key))
    request_hash = digest(dict(source=source_id, **request.model_dump(mode="json")))
    with persistence_guard(write=True), store.reviews.connection() as connection:
        # Resolve the source owner even for a replay; never return a foreign copy.
        source = store._read(owner, source_id)
        require_active(source)
        if store._path(identity).exists():
            previous = store._read(owner, identity)
            if previous["request_sha256"] != request_hash:
                raise ConversationConflict("idempotency_conflict")
            return store._response(connection, owner, previous)
        if source["revision"] != request.expected_revision:
            raise ConversationConflict("revision_conflict")
        if chat_busy(source):
            raise ConversationConflict("task_busy")
        if request.message_index >= len(source["messages"]):
            raise ValueError("Selected message no longer exists")
        context = validate_context_reference(connection, source)
        messages = deepcopy(source["messages"][:request.message_index + 1])
        stamp = now()
        payload = dict(format_version=2, conversation_id=identity, owner_id=owner, patient_id=source["patient_id"],
            result_context=deepcopy(context), context_sha256=source["context_sha256"], request_sha256=request_hash,
            title=_normalize_title(source["title"][:75] + " · 分支"), title_source="manual", revision=0, messages=messages,
            messages_sha256=digest(messages), created_at=stamp, updated_at=stamp,
            branch_origin=dict(conversation_id=source_id, revision=source["revision"], message_index=request.message_index))
        result = store._response(connection, owner, payload)
        store._publish(identity, payload)
        return result
