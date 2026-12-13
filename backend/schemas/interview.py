"""Pydantic v2 schemas for interview slots and appointment booking (SA-75)."""

from datetime import datetime
from typing import Any, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

InterviewModality = Literal["ONLINE", "PRESENTIAL"]
InterviewStatus = Literal[
    "AVAILABLE",
    "SCHEDULED",
    "CONFIRMED",
    "COMPLETED",
    "CANCELLED",
    "NO_SHOW",
]
ManageableInterviewStatus = Literal[
    "SCHEDULED",
    "CONFIRMED",
    "COMPLETED",
    "CANCELLED",
    "NO_SHOW",
]

INTERVIEW_STATUS_LABELS = {
    "AVAILABLE": "Disponible",
    "SCHEDULED": "Planifié",
    "CONFIRMED": "Confirmé",
    "COMPLETED": "Terminé",
    "CANCELLED": "Annulé",
    "NO_SHOW": "Absent",
}

_MODE_ALIASES = {
    "en_ligne": "ONLINE",
    "presentiel": "PRESENTIAL",
    "présentiel": "PRESENTIAL",
}
_STATUS_ALIASES = {
    "planifie": "SCHEDULED",
    "planifié": "SCHEDULED",
    "confirme": "CONFIRMED",
    "confirmé": "CONFIRMED",
    "termine": "COMPLETED",
    "terminé": "COMPLETED",
    "annule": "CANCELLED",
    "annulé": "CANCELLED",
}


def _strip_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _normalize_interview_aliases(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    copied = dict(data)
    if "modality" not in copied and "mode" in copied:
        raw_mode = str(copied["mode"] or "").strip().lower()
        copied["modality"] = _MODE_ALIASES.get(raw_mode, copied["mode"])
    elif isinstance(copied.get("modality"), str):
        raw_mod = copied["modality"].strip().lower()
        copied["modality"] = _MODE_ALIASES.get(raw_mod, copied["modality"].strip().upper())

    if "interview_notes" not in copied and "result_notes" in copied:
        copied["interview_notes"] = copied["result_notes"]

    if isinstance(copied.get("status"), str):
        raw_st = copied["status"].strip().lower()
        copied["status"] = _STATUS_ALIASES.get(raw_st, copied["status"].strip().upper())

    return copied


class InterviewSlotCreate(BaseModel):
    scheduled_at: datetime
    duration_minutes: int = Field(default=30, ge=10, le=180)
    modality: InterviewModality = "ONLINE"
    location_or_link: Optional[str] = Field(default=None, max_length=500)
    interviewer_id: Optional[UUID] = None
    institution_id: Optional[int] = Field(default=None, ge=1)

    @model_validator(mode="before")
    @classmethod
    def apply_aliases(cls, data: Any) -> Any:
        return _normalize_interview_aliases(data)

    @field_validator("location_or_link")
    @classmethod
    def clean_location(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class InterviewSlotBulkCreate(BaseModel):
    slots: List[InterviewSlotCreate] = Field(min_length=1, max_length=50)


class InterviewConfirmRequest(BaseModel):
    application_id: int = Field(ge=1)
    interview_notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("interview_notes")
    @classmethod
    def clean_notes(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class InterviewDirectScheduleCreate(BaseModel):
    application_id: int = Field(ge=1)
    scheduled_at: datetime
    duration_minutes: int = Field(default=30, ge=10, le=180)
    modality: InterviewModality = "ONLINE"
    location_or_link: Optional[str] = Field(default=None, max_length=500)
    interviewer_id: Optional[UUID] = None
    interview_notes: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="before")
    @classmethod
    def apply_aliases(cls, data: Any) -> Any:
        return _normalize_interview_aliases(data)

    @field_validator("location_or_link", "interview_notes")
    @classmethod
    def clean_strings(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class InterviewSlotUpdate(BaseModel):
    scheduled_at: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, ge=10, le=180)
    modality: Optional[InterviewModality] = None
    location_or_link: Optional[str] = Field(default=None, max_length=500)
    status: Optional[ManageableInterviewStatus] = None
    interview_notes: Optional[str] = Field(default=None, max_length=2000)
    interviewer_id: Optional[UUID] = None

    @model_validator(mode="before")
    @classmethod
    def apply_aliases(cls, data: Any) -> Any:
        return _normalize_interview_aliases(data)

    @field_validator("location_or_link", "interview_notes")
    @classmethod
    def clean_strings(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class InterviewSlotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: Optional[int] = None
    application_number: Optional[str] = None
    program_id: Optional[int] = None
    program_name: Optional[str] = None
    interviewer_id: UUID
    interviewer_name: Optional[str] = None
    institution_id: Optional[int] = None
    institution_code: Optional[str] = None
    scheduled_at: datetime
    ends_at: datetime
    duration_minutes: int
    modality: InterviewModality
    location_or_link: Optional[str] = None
    status: InterviewStatus
    status_label: str
    is_reserved: bool
    interview_notes: Optional[str] = None
    booked_at: Optional[datetime] = None
    created_at: datetime


class InterviewSlotDeleteOut(BaseModel):
    deleted_slot_id: int
