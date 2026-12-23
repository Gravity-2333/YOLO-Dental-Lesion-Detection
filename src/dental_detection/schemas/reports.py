from typing import Annotated, Literal
from pydantic import Field
from .common import Contract, ResourceId, UtcTime
from .detection import TaskItemState


class RawSource(Contract):
    source: Literal["raw"]
    raw_version: ResourceId


class ReviewedSource(Contract):
    source: Literal["reviewed"]
    revision_id: ResourceId


ReportTarget = Annotated[RawSource | ReviewedSource, Field(discriminator="source")]


class ReportRequest(Contract):
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    format: Literal["zip", "docx", "png"]
    advice_id: ResourceId | None = None


class ReportAccepted(Contract):
    report_id: ResourceId
    status: Literal["queued"]


class BatchReportResultDetail(Contract):
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    raw_version: ResourceId
    advice_id: ResourceId | None = None
    stale: bool


class ReportDetail(Contract):
    report_id: ResourceId
    patient_id: ResourceId
    task_id: ResourceId
    image_id: ResourceId | None = None
    model_id: ResourceId | None = None
    target: ReportTarget | None = None
    format: str
    status: Literal["queued", "running", "succeeded", "failed", "interrupted"]
    capability: Literal["version_bound", "batch_version_bound", "legacy_unbound"] = "version_bound"
    stale: bool | None = None
    error_code: ResourceId | Literal[""] = ""
    created_at: UtcTime
    completed_at: UtcTime | None = None
    advice_id: ResourceId | None = None
    batch_results: list[BatchReportResultDetail] | None = None
    batch_outcomes: list[TaskItemState] | None = None


class ReportLifecycleState(Contract):
    report_id: ResourceId
    state: Literal["active", "trashed"]
    revision: int = Field(ge=0)
    updated_at: UtcTime | None = None


class ReportLifecycleRequest(Contract):
    expected_revision: int = Field(ge=0)
    trashed: bool
