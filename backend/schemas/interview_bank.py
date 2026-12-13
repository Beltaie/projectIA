"""Pydantic v2 schemas for the interview question bank and grading criteria (SA-78)."""

from datetime import datetime
import re
from typing import Any, Dict, List, Literal, Optional
import unicodedata

from pydantic import BaseModel, Field, field_validator, model_validator

Difficulty = Literal["EASY", "MEDIUM", "HARD"]
QuestionType = Literal["TECHNICAL", "MOTIVATION", "GENERAL", "CASE_STUDY"]
QuestionLanguage = Literal["FR", "EN", "AR"]

DIFFICULTY_LABELS: Dict[str, str] = {
    "EASY": "Facile",
    "MEDIUM": "Moyen",
    "HARD": "Difficile",
}

QUESTION_TYPE_LABELS: Dict[str, str] = {
    "TECHNICAL": "Technique",
    "MOTIVATION": "Motivation",
    "GENERAL": "Général",
    "CASE_STUDY": "Étude de cas",
}

_DIFFICULTY_ALIASES: Dict[str, str] = {
    "easy": "EASY",
    "facile": "EASY",
    "debutant": "EASY",
    "simple": "EASY",
    "medium": "MEDIUM",
    "moyen": "MEDIUM",
    "moyenne": "MEDIUM",
    "intermediaire": "MEDIUM",
    "moderate": "MEDIUM",
    "hard": "HARD",
    "difficile": "HARD",
    "avance": "HARD",
    "expert": "HARD",
}

_TYPE_ALIASES: Dict[str, str] = {
    "technical": "TECHNICAL",
    "technique": "TECHNICAL",
    "tech": "TECHNICAL",
    "motivation": "MOTIVATION",
    "projet": "MOTIVATION",
    "projet_professionnel": "MOTIVATION",
    "general": "GENERAL",
    "generale": "GENERAL",
    "case_study": "CASE_STUDY",
    "cas": "CASE_STUDY",
    "etude_de_cas": "CASE_STUDY",
    "mise_en_situation": "CASE_STUDY",
}

_LANGUAGE_ALIASES: Dict[str, str] = {
    "fr": "FR",
    "francais": "FR",
    "french": "FR",
    "en": "EN",
    "anglais": "EN",
    "english": "EN",
    "ar": "AR",
    "arabe": "AR",
    "arabic": "AR",
}


def _normalize_token(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[\s\-]+", "_", ascii_text.strip().lower()).strip("_")


def normalize_difficulty(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    norm = _normalize_token(value)
    return _DIFFICULTY_ALIASES.get(norm, norm.upper())


def normalize_question_type(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    norm = _normalize_token(value)
    return _TYPE_ALIASES.get(norm, norm.upper())


def normalize_language(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    norm = _normalize_token(value)
    return _LANGUAGE_ALIASES.get(norm, norm.upper())


def _strip_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = " ".join(value.split()) if "\n" not in value else value.strip()
    return cleaned or None


def _clean_string_list(values: Optional[List[str]], *, max_item_len: int = 300) -> List[str]:
    if not values:
        return []
    cleaned: List[str] = []
    seen = set()
    for raw in values:
        item = " ".join((raw or "").split())
        if not item:
            continue
        item = item[:max_item_len]
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


class RubricLevelIn(BaseModel):
    label: str = Field(..., min_length=1, max_length=60)
    min_score: float = Field(..., ge=0.0, le=100.0)
    max_score: float = Field(..., ge=0.0, le=100.0)
    description: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def accept_level_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and "label" not in data and "level" in data:
            copied = dict(data)
            copied["label"] = copied.pop("level")
            return copied
        return data

    @field_validator("label")
    @classmethod
    def clean_label(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Le libellé du palier d'évaluation ne peut pas être vide.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_desc(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)

    @model_validator(mode="after")
    def check_range(self) -> "RubricLevelIn":
        if self.max_score < self.min_score:
            raise ValueError("La borne supérieure d'un palier doit être >= à sa borne inférieure.")
        return self


class InterviewCriterionCreate(BaseModel):
    code: Optional[str] = Field(default=None, max_length=40)
    name: str = Field(..., min_length=2, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)
    max_score: float = Field(default=5.0, gt=0.0, le=100.0)
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    rubric_levels: List[RubricLevelIn] = Field(default_factory=list, max_length=10)
    display_order: int = Field(default=1, ge=0, le=1000)
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: Optional[str]) -> Optional[str]:
        cleaned = _strip_optional(value)
        return cleaned.upper() if cleaned else None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Le nom du critère doit contenir au moins 2 caractères.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)

    @model_validator(mode="after")
    def validate_rubric_bounds(self) -> "InterviewCriterionCreate":
        for lvl in self.rubric_levels:
            if lvl.max_score > self.max_score:
                raise ValueError(
                    f"Le palier '{lvl.label}' ({lvl.max_score}) dépasse le barème maximal ({self.max_score})."
                )
        return self


class InterviewCriterionUpdate(BaseModel):
    code: Optional[str] = Field(default=None, max_length=40)
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)
    max_score: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    weight: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    rubric_levels: Optional[List[RubricLevelIn]] = Field(default=None, max_length=10)
    display_order: Optional[int] = Field(default=None, ge=0, le=1000)
    is_active: Optional[bool] = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: Optional[str]) -> Optional[str]:
        cleaned = _strip_optional(value)
        return cleaned.upper() if cleaned else None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Le nom du critère doit contenir au moins 2 caractères.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)

    @model_validator(mode="after")
    def validate_rubric_bounds(self) -> "InterviewCriterionUpdate":
        if self.rubric_levels is not None and self.max_score is not None:
            for lvl in self.rubric_levels:
                if lvl.max_score > self.max_score:
                    raise ValueError(
                        f"Le palier '{lvl.label}' ({lvl.max_score}) dépasse le barème maximal ({self.max_score})."
                    )
        return self


class InterviewCriterionOut(BaseModel):
    id: int
    program_id: int
    code: Optional[str] = None
    name: str
    description: Optional[str] = None
    max_score: float
    weight: float
    rubric_levels: List[Dict[str, Any]] = Field(default_factory=list)
    display_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class InterviewCriterionDeleteOut(BaseModel):
    deleted_criterion_id: int


class QuestionCriterionLinkIn(BaseModel):
    criterion_id: int = Field(..., ge=1)
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class QuestionCriterionLinkOut(BaseModel):
    criterion_id: int
    criterion_code: Optional[str] = None
    criterion_name: str
    criterion_max_score: float
    weight: float
    notes: Optional[str] = None


def _normalize_question_inputs(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    copied = dict(data)
    if isinstance(copied.get("difficulty"), str):
        copied["difficulty"] = normalize_difficulty(copied["difficulty"])
    if isinstance(copied.get("question_type"), str):
        copied["question_type"] = normalize_question_type(copied["question_type"])
    if isinstance(copied.get("language"), str):
        copied["language"] = normalize_language(copied["language"])
    if "criterion_links" not in copied and copied.get("criterion_ids") is not None:
        copied["criterion_links"] = [{"criterion_id": cid} for cid in copied["criterion_ids"]]
    return copied


class InterviewQuestionCreate(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=100)
    question_text: str = Field(..., min_length=5, max_length=3000)
    reference_answer: str = Field(..., min_length=3, max_length=6000)
    key_points: List[str] = Field(default_factory=list, max_length=25)
    difficulty: Difficulty = "MEDIUM"
    question_type: QuestionType = "TECHNICAL"
    language: QuestionLanguage = "FR"
    max_score: float = Field(default=10.0, gt=0.0, le=100.0)
    expected_duration_minutes: Optional[int] = Field(default=None, ge=1, le=60)
    evaluation_rubric: Optional[str] = Field(default=None, max_length=3000)
    tags: List[str] = Field(default_factory=list, max_length=20)
    is_active: bool = True
    criterion_links: List[QuestionCriterionLinkIn] = Field(default_factory=list, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def apply_aliases(cls, data: Any) -> Any:
        return _normalize_question_inputs(data)

    @field_validator("topic", "evaluation_rubric")
    @classmethod
    def clean_opt(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)

    @field_validator("question_text")
    @classmethod
    def validate_question(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("L'énoncé de la question doit contenir au moins 5 caractères.")
        return cleaned

    @field_validator("reference_answer")
    @classmethod
    def validate_ref_answer(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("La réponse de référence doit contenir au moins 3 caractères.")
        return cleaned

    @field_validator("key_points", "tags")
    @classmethod
    def clean_lists(cls, value: List[str]) -> List[str]:
        return _clean_string_list(value)

    @model_validator(mode="after")
    def validate_unique_links(self) -> "InterviewQuestionCreate":
        seen = set()
        for link in self.criterion_links:
            if link.criterion_id in seen:
                raise ValueError(f"Critère #{link.criterion_id} spécifié en double sur la même question.")
            seen.add(link.criterion_id)
        return self


class InterviewQuestionUpdate(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=100)
    question_text: Optional[str] = Field(default=None, min_length=5, max_length=3000)
    reference_answer: Optional[str] = Field(default=None, min_length=3, max_length=6000)
    key_points: Optional[List[str]] = Field(default=None, max_length=25)
    difficulty: Optional[Difficulty] = None
    question_type: Optional[QuestionType] = None
    language: Optional[QuestionLanguage] = None
    max_score: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    expected_duration_minutes: Optional[int] = Field(default=None, ge=1, le=60)
    evaluation_rubric: Optional[str] = Field(default=None, max_length=3000)
    tags: Optional[List[str]] = Field(default=None, max_length=20)
    is_active: Optional[bool] = None
    criterion_links: Optional[List[QuestionCriterionLinkIn]] = Field(default=None, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def apply_aliases(cls, data: Any) -> Any:
        return _normalize_question_inputs(data)

    @field_validator("topic", "evaluation_rubric")
    @classmethod
    def clean_opt(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)

    @field_validator("question_text")
    @classmethod
    def validate_question(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("L'énoncé de la question doit contenir au moins 5 caractères.")
        return cleaned

    @field_validator("reference_answer")
    @classmethod
    def validate_ref_answer(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("La réponse de référence doit contenir au moins 3 caractères.")
        return cleaned

    @field_validator("key_points", "tags")
    @classmethod
    def clean_lists(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return None
        return _clean_string_list(value)

    @model_validator(mode="after")
    def validate_unique_links(self) -> "InterviewQuestionUpdate":
        if self.criterion_links is not None:
            seen = set()
            for link in self.criterion_links:
                if link.criterion_id in seen:
                    raise ValueError(f"Critère #{link.criterion_id} spécifié en double sur la même question.")
                seen.add(link.criterion_id)
        return self


class InterviewQuestionOut(BaseModel):
    id: int
    program_id: int
    program_code: Optional[str] = None
    topic: Optional[str] = None
    question_text: str
    reference_answer: str
    key_points: List[str] = Field(default_factory=list)
    difficulty: Difficulty
    difficulty_label: str
    question_type: QuestionType
    question_type_label: str
    language: QuestionLanguage
    max_score: float
    expected_duration_minutes: Optional[int] = None
    evaluation_rubric: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    is_active: bool
    criteria: List[QuestionCriterionLinkOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class InterviewQuestionDeleteOut(BaseModel):
    deleted_question_id: int


class InterviewBankSummaryOut(BaseModel):
    program_id: int
    program_code: str
    program_name: str
    institution_code: str
    total_criteria: int
    active_criteria: int
    total_criteria_weight: float
    total_criteria_max_score: float
    total_questions: int
    active_questions: int
    by_difficulty: Dict[str, int]
    by_type: Dict[str, int]
    by_language: Dict[str, int]
    topics: List[str]
    criteria: List[InterviewCriterionOut]
    is_ready_for_interview: bool
