from datetime import date
import re
from typing import Annotated, Literal

from pydantic import BeforeValidator, model_validator

from .common import Contract
from .review import Category

CaseCategory = Category | Literal["none"]
CaseAttention = Literal["high", "medium", "low", "none"]


def parse_day(value):
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


FilterDay = Annotated[date, BeforeValidator(parse_day)]


class CaseFilterQuery(Contract):
    category: CaseCategory | None = None
    attention: CaseAttention | None = None
    date_from: FilterDay | None = None
    date_to: FilterDay | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("Date range is reversed")
        return self

    @property
    def active(self):
        return any(value is not None for value in (self.category, self.attention, self.date_from, self.date_to))


class CaseCategoryChoice(Contract):
    value: CaseCategory
    label: str


class CaseAttentionChoice(Contract):
    value: CaseAttention
    label: str


class CaseFilterOptions(Contract):
    categories: list[CaseCategoryChoice]
    attention_levels: list[CaseAttentionChoice]
