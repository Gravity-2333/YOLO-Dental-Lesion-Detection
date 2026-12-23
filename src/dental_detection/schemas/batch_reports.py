"""Explicit result selections for a version-bound batch report."""
from typing import Literal

from pydantic import Field, model_validator

from .common import Contract, ResourceId
from .reports import ReportTarget


class BatchReportSelection(Contract):
    image_id: ResourceId
    model_id: ResourceId
    target: ReportTarget
    advice_id: ResourceId | None = None


class BatchReportRequest(Contract):
    task_id: ResourceId
    format: Literal["zip", "docx"]
    selections: list[BatchReportSelection] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_selections(self):
        pairs = {(item.image_id, item.model_id) for item in self.selections}
        if len(pairs) != len(self.selections):
            raise ValueError("Duplicate image/model selection")
        if len({item.image_id for item in self.selections}) > 50:
            raise ValueError("A batch report supports at most 50 images")
        if len({item.model_id for item in self.selections}) > 2:
            raise ValueError("A batch report supports at most two models")
        return self
