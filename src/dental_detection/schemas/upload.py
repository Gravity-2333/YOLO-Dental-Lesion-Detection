from typing import Literal
from pydantic import Field
from .common import Contract, ResourceId


class UploadReady(Contract):
    upload_id: ResourceId
    original_name: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    upload_width: int = Field(gt=0)
    upload_height: int = Field(gt=0)
    oriented_width: int = Field(gt=0)
    oriented_height: int = Field(gt=0)
    sha256: str


class UploadOutcome(Contract):
    index: int = Field(ge=0)
    upload: UploadReady | None = None
    error_code: Literal["validation_error", "upload_too_large"] | None = None


class UploadBatch(Contract):
    items: list[UploadOutcome]
