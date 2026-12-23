"""Archived message snapshots share the conversation's atomic publication boundary."""
from copy import deepcopy

from ..review_store import digest, now, ReviewNotFound
from ..schemas.conversations import ConversationHistory
from ..workspace_maintenance import persistence_guard


def validate_history(payload):
    records = payload.get("message_history", {})
    if not isinstance(records, dict):
        raise ValueError("Invalid conversation history")
    for key, record in records.items():
        if not isinstance(record, dict):
            raise ValueError("Invalid conversation snapshot")
        public = ConversationHistory.model_validate({
            name: record[name] for name in ConversationHistory.model_fields})
        if (key != str(public.revision) or public.revision >= payload["revision"]
                or public.conversation_id != payload["conversation_id"]
                or public.message_count != len(public.messages)
                or public.message_index >= len(public.messages)
                or public.messages[public.message_index].role != "user"
                or record.get("messages_sha256") != digest(record["messages"])):
            raise ValueError("Conversation history source mismatch")
    return records


def rewrite_messages(payload, request):
    messages = payload["messages"]
    index = request.message_index
    if index >= len(messages) or messages[index]["role"] != "user":
        raise ValueError("Select a saved user message")
    payload.setdefault("message_history", {})[str(payload["revision"])] = dict(
        conversation_id=payload["conversation_id"], revision=payload["revision"],
        reason=request.operation, message_index=index, archived_at=now(),
        message_count=len(messages), messages=deepcopy(messages), messages_sha256=digest(messages))
    content = request.message if request.operation == "edit" else messages[index]["content"]
    payload["messages"] = deepcopy(messages[:index]) + [dict(role="user", content=content)]


def read_history(store, owner, conversation, revision):
    from .versioned_conversations import validate_context_reference
    with persistence_guard(), store.reviews.connection() as connection:
        payload = store._read(owner, conversation)
        validate_context_reference(connection, payload)
        record = validate_history(payload).get(str(revision))
        if record is None:
            raise ReviewNotFound("Conversation history not found")
        return ConversationHistory.model_validate({
            name: record[name] for name in ConversationHistory.model_fields})
