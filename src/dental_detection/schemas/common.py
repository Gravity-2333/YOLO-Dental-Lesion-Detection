from datetime import timezone
from typing import Annotated, Generic, TypeVar
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

ResourceId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
UtcTime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(timezone.utc))]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class PageQuery(Contract):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


Item = TypeVar("Item")


class Page(Contract, Generic[Item]):
    items: list[Item]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)


class Health(Contract):
    status: str = "ok"
    business_ready: bool = False
