from typing import Literal
from pydantic import Field, model_validator
from .common import Contract, ResourceId, UtcTime
from .reports import ReportTarget


class ConversationCreate(Contract):
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    title: str = Field(default="", max_length=80)
    advice_id: ResourceId | None = None


class MessageMetadata(Contract):
    title: str | None = None
    followups: list[str] | None = None
    followup_action: Literal["fill", "send"] | None = None
    automation_warnings: list[Literal["title_failed", "followups_failed"]] | None = None


class ConversationRename(Contract):
    expected_revision: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=80)


class ConversationMessage(Contract):
    role: Literal["system", "user", "assistant"]
    content: str
    metadata: MessageMetadata | None = None


class ConversationSend(Contract):
    expected_revision: int = Field(ge=0)
    message: str = Field(min_length=1, max_length=20000)
    retry_generation_id: ResourceId | None = None


class ConversationRewrite(Contract):
    expected_revision: int = Field(ge=0)
    message_index: int = Field(ge=0)
    operation: Literal["edit", "regenerate"]
    message: str | None = Field(default=None, min_length=1, max_length=20000)

    @model_validator(mode="after")
    def check_message(self):
        if self.operation == "edit":
            if self.message is None or not self.message.strip():
                raise ValueError("Edited message is required")
        elif self.message is not None:
            raise ValueError("Regeneration uses the saved user message")
        return self


class ConversationHistorySummary(Contract):
    revision: int = Field(ge=0)
    reason: Literal["edit", "regenerate"]
    message_index: int = Field(ge=0)
    archived_at: UtcTime
    message_count: int = Field(ge=1)


class ConversationHistory(ConversationHistorySummary):
    conversation_id: ResourceId
    messages: list[ConversationMessage]


class ConversationBranch(Contract):
    expected_revision: int = Field(ge=0)
    message_index: int = Field(ge=0)


class ConversationOrigin(Contract):
    conversation_id: ResourceId
    revision: int = Field(ge=0)
    message_index: int = Field(ge=0)


class ChatGeneration(Contract):
    generation_id: ResourceId
    status: Literal["queued", "running", "cancelling", "succeeded", "failed", "cancelled", "interrupted"]
    accepted_revision: int = Field(ge=1)
    created_at: UtcTime
    updated_at: UtcTime
    error_code: Literal["", "ai_unavailable", "ai_failed", "generation_interrupted"] = ""


class ChatAccepted(Contract):
    conversation_id: ResourceId
    revision: int = Field(ge=0)
    generation: ChatGeneration


class ConversationLifecycleFields(Contract):
    lifecycle_state: Literal["active", "trashed"] = "active"
    lifecycle_revision: int = Field(default=0, ge=0)
    lifecycle_updated_at: UtcTime | None = None


class ConversationLifecycleRequest(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    expected_lifecycle_revision: int = Field(ge=0, strict=True)
    trashed: bool = Field(strict=True)


class LegacyConversationLifecycleRequest(Contract):
    expected_lifecycle_revision: int = Field(ge=0, strict=True)
    trashed: bool = Field(strict=True)


class ConversationSummary(ConversationLifecycleFields):
    conversation_id: ResourceId
    patient_id: ResourceId
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    raw_version: ResourceId
    title: str
    revision: int = Field(ge=0)
    advice_id: ResourceId | None = None
    stale: bool
    capability: Literal["version_context"] = "version_context"
    created_at: UtcTime
    updated_at: UtcTime


class ConversationDetail(ConversationSummary):
    messages: list[ConversationMessage]
    generation: ChatGeneration | None = None
    branch_origin: ConversationOrigin | None = None
    message_history: list[ConversationHistorySummary] = Field(default_factory=list)


class LegacyConversationSummary(ConversationLifecycleFields):
    record_key: ResourceId
    patient_id: ResourceId
    title: str
    created_at_text: str
    updated_at_text: str
    capability: Literal["legacy_unbound"] = "legacy_unbound"


class LegacyConversationDetail(LegacyConversationSummary):
    messages: list[ConversationMessage]


class LegacyConversationRename(Contract):
    title: str = Field(min_length=1, max_length=80)


class LegacyConversationRenamed(Contract):
    source_record_key: ResourceId
    conversation: LegacyConversationDetail


class LegacyConversationLifecycleChanged(LegacyConversationRenamed):
    pass
