"""Discard/recovery persistence contracts; raw_version fixes image and model identity."""
from pydantic import Field
from .common import Contract, ResourceId, UtcTime
from .review import DraftState, ReviewCommitRequest


class DraftRestoreRequest(ReviewCommitRequest):
    snapshot_id: ResourceId


class DiscardedDraft(Contract):
    snapshot_id: ResourceId
    draft: DraftState


class DraftRecoverySource(Contract):
    raw_version: ResourceId
    snapshot_id: ResourceId
    source_draft_revision: int = Field(ge=0)
    source_base_revision_id: ResourceId | None
    restored_at: UtcTime
    from_older_version: bool


class RestoredDraft(Contract):
    draft: DraftState
    source: DraftRecoverySource
