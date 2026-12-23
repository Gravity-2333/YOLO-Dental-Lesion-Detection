from typing import Literal
from .common import Contract, ResourceId, UtcTime
from pydantic import Field


class LegacyDetection(Contract):
    category: str
    confidence: str
    level: str
    explanation: str
    region: str
    coordinates: list[str]


class LegacyModelHistory(Contract):
    model: str
    detections: list[LegacyDetection]


class LegacyHistoryDetail(Contract):
    record_key: ResourceId
    models: list[LegacyModelHistory]
    report_ids: list[ResourceId] = Field(default_factory=list)
    report_reference_present: bool
    quality_text: str


class LegacyHistorySummary(Contract):
    record_key: ResourceId
    legacy_id: str
    patient_reference: str
    created_at_text: str
    image_name: str
    detection_count_text: str
    classes_text: str
    confidence_text: str
    level: str
    model: str
    advice: str
    capability: Literal["summary_only"] = "summary_only"


HistoryKind = Literal["task", "legacy"]


class HistoryLifecycleState(Contract):
    kind: HistoryKind
    resource_id: ResourceId
    state: Literal["active", "trashed"]
    revision: int = Field(ge=0)
    updated_at: UtcTime | None = None


class HistoryLifecycleRequest(Contract):
    expected_revision: int = Field(ge=0)
    trashed: bool


class HistoryBatchEntry(Contract):
    resource_id: ResourceId
    expected_revision: int = Field(ge=0)


class HistoryBatchRequest(Contract):
    kind: HistoryKind
    patient_reference: str = Field(min_length=1, max_length=200)
    trashed: bool
    entries: list[HistoryBatchEntry] = Field(min_length=1)


class HistoryBatchPreview(Contract):
    kind: HistoryKind
    patient_reference: str = Field(min_length=1, max_length=200)
    trashed: bool
    entries: list[HistoryBatchEntry]
    skipped_running: int = Field(ge=0)


class HistoryBatchResult(Contract):
    kind: HistoryKind
    patient_reference: str
    trashed: bool
    count: int = Field(ge=1)
    request_sha256: ResourceId
