from pydantic import Field
from .common import Contract


class ErrorResponse(Contract):
    code: str
    message: str
    request_id: str
    details: dict[str, str | int | bool] = Field(default_factory=dict)
