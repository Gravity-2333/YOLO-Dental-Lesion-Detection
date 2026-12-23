from typing import Literal
from pydantic import Field
from .common import Contract, ResourceId, UtcTime
from .reports import ReportTarget


class AdviceRequest(Contract):
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    mode: Literal["local", "ai"] = "local"


class AdviceAccepted(Contract):
    advice_id: ResourceId
    status: Literal["queued"]


class AdviceDetail(Contract):
    advice_id: ResourceId
    patient_id: ResourceId
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    requested_mode: Literal["local", "ai"]
    provider: Literal["local", "ai"] | None = None
    status: Literal["queued", "running", "succeeded", "failed", "interrupted"]
    text: str = ""
    stale: bool
    warning_code: ResourceId | Literal[""] = ""
    created_at: UtcTime
    completed_at: UtcTime | None = None
