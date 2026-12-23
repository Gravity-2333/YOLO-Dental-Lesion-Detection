from typing import Literal, Annotated
from pydantic import Field, model_validator
from .common import Contract, ResourceId, UtcTime
from .review import Category

TaskState = Literal["queued", "running", "succeeded", "partial", "failed", "cancelled", "interrupted"]
DeviceMode = Literal["auto", "cpu", "cuda"]
PersistenceState = Literal["not_requested", "pending", "saved", "failed"]


class DetectionOptions(Contract):
    model_ids: list[ResourceId] = Field(min_length=1, max_length=2)
    conf: float = Field(default=0.25, ge=0.01, le=0.99)
    iou: float = Field(default=0.7, ge=0.01, le=0.99)
    device: DeviceMode = "auto"
    use_clahe: bool = False
    auto_save: bool = False

    @model_validator(mode="after")
    def unique_models(self):
        if len(set(self.model_ids)) != len(self.model_ids):
            raise ValueError("Models must be unique")
        return self


class DetectionRequest(DetectionOptions):
    patient_id: ResourceId
    upload_ids: list[ResourceId] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_uploads(self):
        if len(set(self.upload_ids)) != len(self.upload_ids):
            raise ValueError("Uploads must be unique")
        return self


ItemOrdinal = Annotated[int, Field(ge=0, le=49, strict=True)]


class RedetectionRequest(DetectionOptions):
    item_ordinals: list[ItemOrdinal] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_images(self):
        if len(set(self.item_ordinals)) != len(self.item_ordinals):
            raise ValueError("Images must be unique")
        return self


class RedetectionSource(Contract):
    task_id: ResourceId
    item_ordinals: list[ItemOrdinal] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_items(self):
        if len(set(self.item_ordinals)) != len(self.item_ordinals):
            raise ValueError("Source items must be unique")
        return self


class TaskAccepted(Contract):
    task_id: ResourceId
    status: Literal["queued"]


class TaskModelResult(Contract):
    model_id: ResourceId
    raw_version: ResourceId
    revision_id: ResourceId | None = None
    model_input_asset_id: ResourceId | None = None
    annotated_asset_id: ResourceId | None = None


class TaskResultRefs(Contract):
    models: list[TaskModelResult] = Field(default_factory=list)
    case_id: ResourceId | None = None


class ItemCompletion(Contract):
    status: Literal["succeeded", "partial", "failed"]
    persistence_status: Literal["not_requested", "saved", "failed"]
    image_id: ResourceId | None = None
    result_refs: TaskResultRefs = Field(default_factory=TaskResultRefs)
    error_code: ResourceId | Literal[""] = ""


class TaskItemState(Contract):
    ordinal: int = Field(ge=0)
    upload_id: ResourceId
    image_id: ResourceId | None = None
    status: TaskState
    persistence_status: PersistenceState
    error_code: ResourceId | Literal[""] = ""
    result_refs: TaskResultRefs = Field(default_factory=TaskResultRefs)


class TaskModelParameters(Contract):
    model_id: ResourceId
    input_size: int | None = Field(default=None, gt=0, le=16384)
    class_map: dict[str, Category] = Field(default_factory=dict)


class TaskParameters(Contract):
    conf: float = Field(ge=0.01, le=0.99)
    iou: float = Field(ge=0.01, le=0.99)
    device: DeviceMode
    use_clahe: bool
    auto_save: bool
    models: list[TaskModelParameters] = Field(default_factory=list, max_length=2)
    cuda_available: bool | None = None


class TaskDetail(Contract):
    task_id: ResourceId
    patient_id: ResourceId
    status: TaskState
    cancel_requested: bool
    created_at: UtcTime
    started_at: UtcTime | None = None
    completed_at: UtcTime | None = None
    items: list[TaskItemState]
    model_ids: list[ResourceId] = Field(default_factory=list)
    resolved_device: Literal["cpu", "cuda:0"] | None = None
    device_notice: Literal["cpu_fallback"] | None = None
    parameters: TaskParameters | None = None
    redetection_source: RedetectionSource | None = None
