from datetime import date, datetime
import re
from typing import Optional, List
from pydantic import BaseModel, ConfigDict, Field, field_validator

_CATALOG_ACAD_YEAR_RE = re.compile(r"^(\d{4})/(\d{4})$")


def _check_optional_academic_year(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    match = _CATALOG_ACAD_YEAR_RE.match(cleaned)
    if not match or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError("Année universitaire invalide (format attendu : AAAA/AAAA, ex: 2026/2027).")
    return cleaned


def _clean_catalog_competencies(items: Optional[List[str]]) -> Optional[List[str]]:
    if items is None:
        return None
    cleaned: List[str] = []
    seen = set()
    for item in items:
        val = " ".join(str(item or "").split())
        if val and val.lower() not in seen:
            seen.add(val.lower())
            cleaned.append(val)
    return cleaned


class InstitutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name_fr: str
    name_ar: Optional[str] = None


class ProgramBase(BaseModel):
    code: str
    name_fr: str
    name_ar: Optional[str] = None
    track: str
    duration_years: Optional[int] = None
    language_of_instruction: str
    description_fr: Optional[str] = None
    description_ar: Optional[str] = None
    career_outcomes_fr: Optional[str] = None
    career_outcomes_ar: Optional[str] = None
    is_active: bool = True


class ProgramCreate(ProgramBase):
    institution_id: int


class ProgramOut(ProgramBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    institution_id: int
    institution_code: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class FeePromotionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    condition_fr: str
    condition_ar: Optional[str] = None
    discount_type: str
    discount_value: float
    start_date: date
    end_date: date
    source: str


class TuitionFeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    program_id: int
    academic_year: str
    fee_type: str
    amount: float
    currency: str
    source: str
    promotions: List[FeePromotionOut] = []


class AdmissionConditionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    program_id: int
    academic_year: str
    required_diploma: Optional[str] = None
    condition_fr: str
    condition_ar: Optional[str] = None
    source: str


class DeadlineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    program_id: int
    academic_year: str
    deadline_type: str
    deadline_date: date
    notes: Optional[str] = None
    source: str


class ProgramDetailOut(ProgramOut):
    admission_conditions: List[AdmissionConditionOut] = []
    tuition_fees: List[TuitionFeeOut] = []
    deadlines: List[DeadlineOut] = []


class ProgramCourseBase(BaseModel):
    code: Optional[str] = Field(default=None, max_length=50)
    title: str = Field(min_length=1, max_length=255)
    semester: Optional[str] = Field(default=None, max_length=40)
    academic_year: Optional[str] = Field(default=None, max_length=9)
    credits: Optional[float] = Field(default=None, ge=0.0, le=60.0)
    hours_total: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    hours_lecture: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    hours_td_tp: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    description: Optional[str] = Field(default=None, max_length=4000)
    competencies: List[str] = Field(default_factory=list)
    is_required: bool = True
    source: str = Field(default="OFFICIAL SYLLABUS", min_length=1, max_length=255)

    @field_validator("title")
    @classmethod
    def check_title(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("L'intitulé de la matière ne peut pas être vide.")
        return cleaned

    @field_validator("code", "semester", "description", "source")
    @classmethod
    def clean_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("academic_year")
    @classmethod
    def validate_acad_year(cls, value: Optional[str]) -> Optional[str]:
        return _check_optional_academic_year(value)

    @field_validator("competencies")
    @classmethod
    def normalize_competencies(cls, value: List[str]) -> List[str]:
        return _clean_catalog_competencies(value) or []


class ProgramCourseCreate(ProgramCourseBase):
    pass


class ProgramCourseUpdate(BaseModel):
    code: Optional[str] = Field(default=None, max_length=50)
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    semester: Optional[str] = Field(default=None, max_length=40)
    academic_year: Optional[str] = Field(default=None, max_length=9)
    credits: Optional[float] = Field(default=None, ge=0.0, le=60.0)
    hours_total: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    hours_lecture: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    hours_td_tp: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    description: Optional[str] = Field(default=None, max_length=4000)
    competencies: Optional[List[str]] = None
    is_required: Optional[bool] = None
    source: Optional[str] = Field(default=None, min_length=1, max_length=255)

    @field_validator("title")
    @classmethod
    def check_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("L'intitulé de la matière ne peut pas être vide.")
        return cleaned

    @field_validator("code", "semester", "description", "source")
    @classmethod
    def clean_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("academic_year")
    @classmethod
    def validate_acad_year(cls, value: Optional[str]) -> Optional[str]:
        return _check_optional_academic_year(value)

    @field_validator("competencies")
    @classmethod
    def normalize_competencies(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        return _clean_catalog_competencies(value)


class ProgramCourseOut(ProgramCourseBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    program_id: int
    created_at: datetime
    updated_at: datetime


class ProgramCourseImportOut(BaseModel):
    imported_count: int
    courses: List[ProgramCourseOut] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
