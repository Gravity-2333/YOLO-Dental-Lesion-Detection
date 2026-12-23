from typing import Literal
from pydantic import Field
from .common import Contract, ResourceId, UtcTime


class CaseSummary(Contract):
    case_id: ResourceId
    patient_id: ResourceId
    task_id: ResourceId | None = None
    title: str
    note: str
    created_at: UtcTime
    capability: Literal["summary_only", "snapshot"]
    time_basis: Literal["saved", "imported"] = "saved"
    legacy_case_number: str | None = None
    legacy_saved_at: str | None = None


class LegacyDecision(Contract):
    category: str
    included: bool


class LegacyOperation(Contract):
    action: str
    box_id: str
    at: str
    before: dict[str, LegacyDecision]
    after: dict[str, LegacyDecision]


class LegacyModelHistory(Contract):
    model_name: str
    operations: list[LegacyOperation]


class LegacyCaseSource(Contract):
    source_id: ResourceId
    case_number: str
    saved_at: str
    note: str
    histories: list[LegacyModelHistory]


class CaseModel(Contract):
    model_id: ResourceId
    display_name: str
    raw_version: ResourceId
    revision_id: ResourceId | None = None
    model_input_asset_id: ResourceId | None = None
    annotated_asset_id: ResourceId | None = None


class CaseDetail(CaseSummary):
    image_id: ResourceId | None = None
    original_asset_id: ResourceId | None = None
    model_input_asset_id: ResourceId | None = None
    models: list[CaseModel] = Field(default_factory=list)
    legacy_sources: list[LegacyCaseSource] = Field(default_factory=list)


class SaveCaseRequest(Contract):
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    title: str = ""
    note: str = ""
    preserve_draft: bool = False


class CaseLifecycleState(Contract):
    case_id: ResourceId
    state: Literal["active", "trashed"]
    revision: int = Field(ge=0)
    updated_at: UtcTime | None = None


class CaseLifecycleRequest(Contract):
    expected_revision: int = Field(ge=0)
    trashed: bool
