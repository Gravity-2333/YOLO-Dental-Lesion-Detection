from pydantic import Field, field_validator
from .common import Contract, ResourceId, UtcTime


class PatientInput(Contract):
    display_name: str = Field(min_length=1)
    external_reference: str = ""
    notes: str = ""


class Patient(PatientInput):
    patient_id: ResourceId
    created_at: UtcTime
    updated_at: UtcTime
    archived: bool


class PatientWriteRequest(PatientInput):
    display_name: str = Field(min_length=1, max_length=120)
    external_reference: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=4000)

    @field_validator("display_name", "external_reference", "notes", mode="before")
    @classmethod
    def normalize_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("display_name")
    @classmethod
    def nonblank_name(cls, value):
        if not value:
            raise ValueError("Patient name cannot be blank")
        return value


class PatientUpdateRequest(PatientWriteRequest):
    expected_updated_at: UtcTime


class PatientArchiveRequest(Contract):
    archived: bool
    expected_updated_at: UtcTime
