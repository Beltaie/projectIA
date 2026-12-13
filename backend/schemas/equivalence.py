"""Pydantic v2 schemas for candidate equivalence dossiers (SA-70)."""

from datetime import datetime
import re
from typing import Any, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EquivalenceDocumentKind = Literal["TRANSCRIPT", "COURSE_DESCRIPTION"]
EquivalenceDossierStatus = Literal["DRAFT", "SUBMITTED", "TO_REVIEW", "APPROVED", "REJECTED"]
ExtractionStatusLiteral = Literal["complete", "incomplete", "failed"]

_ACADEMIC_YEAR_RE = re.compile(r"^(\d{4})/(\d{4})$")


def _validate_academic_year_str(value: str) -> str:
    cleaned = value.strip()
    match = _ACADEMIC_YEAR_RE.match(cleaned)
    if not match or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError("Année universitaire invalide (format attendu : AAAA/AAAA, ex: 2026/2027).")
    return cleaned


def _strip_optional_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _clean_competencies(items: Optional[List[str]]) -> Optional[List[str]]:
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


class EquivalenceDossierCreate(BaseModel):
    target_program_id: int = Field(ge=1)
    academic_year: str = Field(min_length=9, max_length=9)
    previous_institution: Optional[str] = Field(default=None, max_length=255)
    previous_diploma: Optional[str] = Field(default=None, max_length=255)
    candidate_comment: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("academic_year")
    @classmethod
    def check_academic_year(cls, value: str) -> str:
        return _validate_academic_year_str(value)

    @field_validator("previous_institution", "previous_diploma", "candidate_comment")
    @classmethod
    def normalize_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional_text(value)


class EquivalenceDossierUpdate(BaseModel):
    target_program_id: Optional[int] = Field(default=None, ge=1)
    academic_year: Optional[str] = Field(default=None, min_length=9, max_length=9)
    previous_institution: Optional[str] = Field(default=None, max_length=255)
    previous_diploma: Optional[str] = Field(default=None, max_length=255)
    candidate_comment: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("academic_year")
    @classmethod
    def check_academic_year(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_academic_year_str(value)

    @field_validator("previous_institution", "previous_diploma", "candidate_comment")
    @classmethod
    def normalize_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional_text(value)


class EquivalenceCourseBase(BaseModel):
    code: Optional[str] = Field(default=None, max_length=50)
    semester: Optional[str] = Field(default=None, max_length=40)
    academic_year: Optional[str] = Field(default=None, max_length=20)
    credits: Optional[float] = Field(default=None, ge=0.0, le=60.0)
    hours_total: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    hours_lecture: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    hours_td_tp: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    grade: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    grade_scale: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    grade_raw: Optional[str] = Field(default=None, max_length=40)
    description: Optional[str] = Field(default=None, max_length=4000)

    @field_validator("code", "semester", "academic_year", "grade_raw", "description")
    @classmethod
    def strip_text_fields(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional_text(value)


class EquivalenceCourseCreate(EquivalenceCourseBase):
    title: str = Field(min_length=1, max_length=255)
    competencies: List[str] = Field(default_factory=list)
    is_verified_by_candidate: bool = True

    @field_validator("title")
    @classmethod
    def check_title(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("L'intitulé de la matière ne peut pas être vide.")
        return cleaned

    @field_validator("competencies")
    @classmethod
    def normalize_competencies(cls, value: List[str]) -> List[str]:
        return _clean_competencies(value) or []


class EquivalenceCourseUpdate(EquivalenceCourseBase):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    competencies: Optional[List[str]] = None
    is_verified_by_candidate: Optional[bool] = None

    @field_validator("title")
    @classmethod
    def check_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("L'intitulé de la matière ne peut pas être vide.")
        return cleaned

    @field_validator("competencies")
    @classmethod
    def normalize_competencies(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        return _clean_competencies(value)


class EquivalenceCourseBulkItem(EquivalenceCourseUpdate):
    id: Optional[int] = Field(default=None, ge=1)


class EquivalenceCourseBulkUpdate(BaseModel):
    courses: List[EquivalenceCourseBulkItem] = Field(min_length=1, max_length=200)
    replace_all: bool = False


class EquivalenceCourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dossier_id: int
    source_document_id: Optional[int] = None
    code: Optional[str] = None
    title: str
    semester: Optional[str] = None
    academic_year: Optional[str] = None
    credits: Optional[float] = None
    hours_total: Optional[float] = None
    hours_lecture: Optional[float] = None
    hours_td_tp: Optional[float] = None
    grade: Optional[float] = None
    grade_scale: Optional[float] = None
    grade_raw: Optional[str] = None
    description: Optional[str] = None
    competencies: List[str] = Field(default_factory=list)
    is_verified_by_candidate: bool
    extraction_confidence: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class EquivalenceDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dossier_id: int
    document_kind: EquivalenceDocumentKind
    original_filename: str
    file_path: str
    file_type: Literal["pdf", "docx"]
    size_bytes: int
    sha256: str
    extraction_status: ExtractionStatusLiteral
    extraction_warnings: List[str] = Field(default_factory=list)
    extracted_text: str
    extracted_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class EquivalenceDocumentUploadResponse(BaseModel):
    document: EquivalenceDocumentOut
    extracted_courses: List[EquivalenceCourseOut] = Field(default_factory=list)
    dossier_metadata_updated: bool = False


class EquivalenceDocumentDeleteOut(BaseModel):
    deleted_document_id: int
    deleted_courses_count: int


class EquivalenceCourseDeleteOut(BaseModel):
    deleted_course_id: int


class EquivalenceDossierSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dossier_number: str
    candidate_id: UUID
    target_program_id: int
    target_program_code: Optional[str] = None
    target_program_name: Optional[str] = None
    academic_year: str
    previous_institution: Optional[str] = None
    previous_diploma: Optional[str] = None
    candidate_comment: Optional[str] = None
    status: EquivalenceDossierStatus
    submitted_at: Optional[datetime] = None
    documents_count: int = 0
    courses_count: int = 0
    verified_courses_count: int = 0
    created_at: datetime
    updated_at: datetime


class EquivalenceDossierDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dossier_number: str
    candidate_id: UUID
    target_program_id: int
    target_program_code: Optional[str] = None
    target_program_name: Optional[str] = None
    academic_year: str
    previous_institution: Optional[str] = None
    previous_diploma: Optional[str] = None
    candidate_comment: Optional[str] = None
    status: EquivalenceDossierStatus
    submitted_at: Optional[datetime] = None
    documents: List[EquivalenceDocumentOut] = Field(default_factory=list)
    courses: List[EquivalenceCourseOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


CourseMatchStatus = Literal["MATCHED", "PARTIAL", "MISSING"]


class CandidateMatchedCourseRef(BaseModel):
    candidate_course_id: int
    code: Optional[str] = None
    title: str
    credits: Optional[float] = None
    hours_total: Optional[float] = None
    is_verified_by_candidate: bool
    pairwise_score: float


class CourseComparisonItemOut(BaseModel):
    official_course_id: int
    official_code: Optional[str] = None
    official_title: str
    semester: Optional[str] = None
    is_required: bool
    official_credits: Optional[float] = None
    official_hours_total: Optional[float] = None
    official_competencies: List[str] = Field(default_factory=list)
    status: CourseMatchStatus
    overall_score: float
    content_score: float
    competency_score: Optional[float] = None
    credits_ratio: Optional[float] = None
    hours_ratio: Optional[float] = None
    matched_candidate_credits: Optional[float] = None
    matched_candidate_hours_total: Optional[float] = None
    credits_delta: Optional[float] = None
    hours_delta: Optional[float] = None
    covered_competencies: List[str] = Field(default_factory=list)
    missing_competencies: List[str] = Field(default_factory=list)
    criteria_used: List[str] = Field(default_factory=list)
    matched_candidate_courses: List[CandidateMatchedCourseRef] = Field(default_factory=list)
    explanation: str


class MissingOfficialCourseOut(BaseModel):
    official_course_id: int
    code: Optional[str] = None
    title: str
    semester: Optional[str] = None
    is_required: bool
    credits: Optional[float] = None
    hours_total: Optional[float] = None
    best_candidate_score: float
    reason: str


class UnmatchedCandidateCourseOut(BaseModel):
    candidate_course_id: int
    code: Optional[str] = None
    title: str
    credits: Optional[float] = None
    hours_total: Optional[float] = None
    best_official_title: Optional[str] = None
    best_score: float


class EquivalenceComparisonResultOut(BaseModel):
    dossier_id: int
    dossier_number: str
    target_program_id: int
    target_program_code: str
    target_program_name: str
    indicative_equivalence_rate: float
    total_official_courses: int
    matched_courses_count: int
    partial_courses_count: int
    missing_courses_count: int
    official_credits_total: float
    covered_credits_indicative: float
    official_hours_total: float
    covered_hours_indicative: float
    has_unverified_candidate_courses: bool
    course_comparisons: List[CourseComparisonItemOut] = Field(default_factory=list)
    missing_courses: List[MissingOfficialCourseOut] = Field(default_factory=list)
    unmatched_candidate_courses: List[UnmatchedCandidateCourseOut] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    disclaimer: str


EquivalenceReportStatus = Literal["TO_REVIEW", "APPROVED", "REJECTED"]
EquivalenceDecisionChoice = Literal["APPROVED", "REJECTED"]


class EquivalenceDecisionRequest(BaseModel):
    decision: EquivalenceDecisionChoice
    decision_comment: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("decision_comment")
    @classmethod
    def clean_comment(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional_text(value)

    @model_validator(mode="after")
    def require_comment_on_rejection(self) -> "EquivalenceDecisionRequest":
        if self.decision == "REJECTED" and not self.decision_comment:
            raise ValueError("Un commentaire justificatif est obligatoire en cas de refus.")
        return self


class EquivalenceReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dossier_id: int
    dossier_number: Optional[str] = None
    target_program_id: int
    target_program_code: Optional[str] = None
    target_program_name: Optional[str] = None
    generated_by_id: Optional[UUID] = None
    status: EquivalenceReportStatus
    status_label: str
    indicative_equivalence_rate: float
    total_official_courses: int
    matched_courses_count: int
    partial_courses_count: int
    missing_courses_count: int
    comparison_snapshot: dict[str, Any] = Field(default_factory=dict)
    missing_courses_snapshot: List[dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    reviewer_id: Optional[UUID] = None
    reviewer_name: Optional[str] = None
    decision_comment: Optional[str] = None
    decided_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
