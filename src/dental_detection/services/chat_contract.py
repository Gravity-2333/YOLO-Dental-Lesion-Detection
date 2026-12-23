"""Private durable chat generation records, with no credentials or client roles."""
from typing import Literal
from pydantic import Field

from ..schemas.common import Contract, ResourceId, UtcTime
from ..review_store import digest
from .conversation_history import validate_history
from ..schemas.conversations import ConversationSend as ChatSend, ChatGeneration

ACTIVE_CHAT = {"queued", "running", "cancelling"}


class ChatJob(Contract):
    generation_id: ResourceId
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: Literal["queued", "running", "cancelling", "succeeded", "failed", "cancelled", "interrupted"]
    message_index: int = Field(ge=0)
    accepted_revision: int = Field(ge=1)
    messages_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    context_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: UtcTime
    updated_at: UtcTime
    error_code: Literal["", "ai_unavailable", "ai_failed", "generation_interrupted"] = ""


def validate_generations(payload):
    records = payload.get("generations", {})
    if not isinstance(records, dict):
        raise ValueError("Invalid chat generations")
    history = validate_history(payload)
    sources = [payload["messages"], *(record["messages"] for record in history.values())]
    active = 0
    for identity, value in records.items():
        job = ChatJob.model_validate(value)
        if (identity != job.generation_id or len(identity) != 64
                or job.accepted_revision > payload["revision"]
                or job.context_sha256 != payload["context_sha256"]
                or not any(job.message_index < len(messages)
                    and messages[job.message_index]["role"] == "user"
                    and digest(messages[:job.message_index + 1]) == job.messages_sha256
                    for messages in sources)):
            raise ValueError("Chat generation identity or source mismatch")
        if job.status in ACTIVE_CHAT:
            active += 1
            if (job.accepted_revision != payload["revision"]
                    or job.message_index != len(payload["messages"]) - 1
                    or job.messages_sha256 != digest(payload["messages"])):
                raise ValueError("Active chat generation messages changed")
    if active > 1:
        raise ValueError("Multiple active generations for one conversation")
    latest = payload.get("latest_generation_id")
    if (records and latest not in records) or (not records and latest is not None):
        raise ValueError("Latest chat generation missing")
    return records


def chat_busy(payload):
    return any(value["status"] in ACTIVE_CHAT for value in validate_generations(payload).values())


def public_generation(job):
    return ChatGeneration.model_validate({key: job[key] for key in ChatGeneration.model_fields})
