from typing import Literal
from .common import Contract


class ApplicationMetadata(Contract):
    build_id: str | None
    api_schema_sha256: str
    frontend_schema_sha256: str | None
    mode: Literal["api-only", "layout-preview", "application"]
    compatible: bool
