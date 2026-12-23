from typing import Annotated, Literal
from pydantic import Field, model_validator
from .common import Contract, ResourceId, UtcTime

Category = Literal["Caries", "Periapical_Lesion", "Impacted"]


class OriginalRectangle(Contract):
    x1: float = Field(ge=0)
    y1: float = Field(ge=0)
    x2: float = Field(gt=0)
    y2: float = Field(gt=0)

    @model_validator(mode="after")
    def ordered_rectangle(self):
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("Rectangle must have positive area")
        return self


class Rectangle(OriginalRectangle):

    @model_validator(mode="after")
    def valid_rectangle(self):
        if self.x2 - self.x1 < 2 or self.y2 - self.y1 < 2:
            raise ValueError("Rectangle must have width and height of at least 2 pixels")
        return self


class DraftBox(Contract):
    box_id: ResourceId
    category: Category
    rectangle: Rectangle
    included: bool
    confirmed: bool


class ModelBox(DraftBox):
    # The store enforces the 2-pixel editing minimum against the immutable raw box.
    rectangle: OriginalRectangle
    source: Literal["model"]
    raw_box_id: ResourceId


class ManualBox(DraftBox):
    source: Literal["manual"]
    confidence: None = None


class DraftSyncRequest(Contract):
    all_confirmed: bool = False
    expected_draft_revision: int = Field(ge=0)
    epoch: int = Field(ge=1)
    raw_version: ResourceId
    boxes: list[Annotated[ModelBox | ManualBox, Field(discriminator="source")]]

    @model_validator(mode="after")
    def unique_boxes(self):
        ids = [box.box_id for box in self.boxes]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate box IDs")
        return self


class ReviewCommitRequest(Contract):
    expected_draft_revision: int = Field(ge=0)
    epoch: int = Field(ge=1)


class ReviewRevision(Contract):
    revision_id: ResourceId
    parent_revision_id: ResourceId | None
    raw_version: ResourceId
    review_status: Literal["unreviewed", "confirmed", "modified"]
    all_confirmed: bool
    created_at: UtcTime


ReviewBox = Annotated[ModelBox | ManualBox, Field(discriminator="source")]


class RawPrediction(Contract):
    raw_box_id: ResourceId
    category: Category
    confidence: float = Field(ge=0, le=1)
    x1: float = Field(ge=0)
    y1: float = Field(ge=0)
    x2: float = Field(gt=0)
    y2: float = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self):
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("Invalid raw rectangle")
        return self


class RawResult(Contract):
    task_id: ResourceId
    image_id: ResourceId
    model_id: ResourceId
    raw_version: ResourceId
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    predictions: list[RawPrediction]


class DraftState(Contract):
    all_confirmed: bool = False
    raw_version: ResourceId
    base_revision_id: ResourceId | None
    draft_revision: int = Field(ge=0)
    boxes: list[ReviewBox]
    updated_at: UtcTime


class FormalResult(Contract):
    revision: ReviewRevision
    boxes: list[ReviewBox]
