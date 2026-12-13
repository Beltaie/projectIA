"""Pydantic v2 schemas for candidate pre-registration and applications (SA-74)."""

from datetime import datetime
import re
from typing import Any, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ApplicationStatus = Literal[
    "DRAFT",
    "SUBMITTED",
    "UNDER_REVIEW",
    "INTERVIEW_REQUIRED",
    "ACCEPTED",
    "REJECTED",
    "WAITLISTED",
    "CANCELLED",
]
ReviewApplicationStatus = Literal[
    "UNDER_REVIEW",
    "INTERVIEW_REQUIRED",
    "ACCEPTED",
    "REJECTED",
    "WAITLISTED",
]
TargetCampus = Literal["IIT", "ISB", "ALL"]

APPLICATION_STATUS_LABELS = {
    "DRAFT": "Brouillon",
    "SUBMITTED": "Soumise",
    "UNDER_REVIEW": "En cours d'examen",
    "INTERVIEW_REQUIRED": "Entretien requis",
    "ACCEPTED": "Acceptée",
    "REJECTED": "Refusée",
    "WAITLISTED": "Liste d'attente",
    "CANCELLED": "Annulée",
}

_ACADEMIC_YEAR_RE = re.compile(r"^(\d{4})/(\d{4})$")


def _validate_academic_year(value: str) -> str:
    cleaned = value.strip()
    match = _ACADEMIC_YEAR_RE.match(cleaned)
    if not match or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError("Année universitaire invalide (format attendu : AAAA/AAAA, ex: 2026/2027).")
    return cleaned


def _strip_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class _ApplicationPayloadMixin(BaseModel):
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    bac_type: Optional[str] = Field(default=None, max_length=50)
    bac_year: Optional[int] = Field(default=None, ge=1990, le=2035)
    bac_average: Optional[float] = Field(default=None, ge=0.0, le=20.0)
    current_level: Optional[str] = Field(default=None, max_length=50)
    target_campus: Optional[TargetCampus] = None
    career_objective: Optional[str] = Field(default=None, max_length=2000)
    motivation_text: Optional[str] = Field(default=None, max_length=4000)

    @model_validator(mode="before")
    @classmethod
    def map_legacy_aliases(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        copied = dict(data)
        if "bac_type" not in copied and "bac_section" in copied:
            copied["bac_type"] = copied["bac_section"]
        if "motivation_text" not in copied and "notes" in copied:
            copied["motivation_text"] = copied["notes"]
        return copied

    @field_validator(
        "first_name",
        "last_name",
        "phone",
        "bac_type",
        "current_level",
        "career_objective",
        "motivation_text",
    )
    @classmethod
    def clean_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class ApplicationCreate(_ApplicationPayloadMixin):
    program_id: int = Field(ge=1)
    academic_year: str = Field(default="2026/2027", min_length=9, max_length=9)
    submit: bool = False

    @field_validator("academic_year")
    @classmethod
    def check_academic_year(cls, value: str) -> str:
        return _validate_academic_year(value)


class ApplicationUpdate(_ApplicationPayloadMixin):
    program_id: Optional[int] = Field(default=None, ge=1)
    academic_year: Optional[str] = Field(default=None, min_length=9, max_length=9)

    @field_validator("academic_year")
    @classmethod
    def check_academic_year(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_academic_year(value)


class ApplicationCandidateSnapshotOut(BaseModel):
    user_id: UUID
    email: str
    first_name: str
    last_name: str
    phone: Optional[str] = None
    bac_type: Optional[str] = None
    bac_year: Optional[int] = None
    bac_average: Optional[float] = None
    current_level: Optional[str] = None
    target_campus: Optional[str] = None
    career_objective: Optional[str] = None


class ApplicationProgramSummaryOut(BaseModel):
    id: int
    code: str
    name_fr: str
    track: str
    institution_id: int
    institution_code: Optional[str] = None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_number: str
    candidate_id: UUID
    program_id: int
    academic_year: str
    status: ApplicationStatus
    status_label: str
    motivation_text: Optional[str] = None
    qcm_score: Optional[float] = None
    qcm_completed_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    missing_required_fields: List[str] = Field(default_factory=list)
    is_ready_to_submit: bool = False
    candidate: ApplicationCandidateSnapshotOut
    program: ApplicationProgramSummaryOut


class ApplicationDeleteOut(BaseModel):
    deleted_application_id: int


class ApplicationStatusUpdate(BaseModel):
    status: ReviewApplicationStatus
    comments: Optional[str] = Field(default=None, max_length=2000)
    score: Optional[float] = Field(default=None, ge=0.0, le=20.0)

    @field_validator("comments")
    @classmethod
    def clean_comments(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)
