"""Pydantic v2 schemas for interview answer evaluation and assessment reports (SA-80)."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

EvaluationMethod = Literal["DETERMINISTIC", "OLLAMA_LLM", "HYBRID"]
ReportStatus = Literal["GENERATED", "VALIDATED", "NEEDS_COMPLEMENT"]
EstimatedLevel = Literal[
    "INSUFFICIENT_DATA",
    "BEGINNER",
    "INTERMEDIATE",
    "GOOD",
    "EXCELLENT",
]
ReliabilityStatus = Literal["RELIABLE", "PARTIAL", "UNRELIABLE"]

ESTIMATED_LEVEL_LABELS: Dict[str, str] = {
    "INSUFFICIENT_DATA": "Évaluation impossible — données insuffisantes",
    "BEGINNER": "Niveau insuffisant / Fragile",
    "INTERMEDIATE": "Niveau intermédiaire / À consolider",
    "GOOD": "Bon niveau",
    "EXCELLENT": "Très bon niveau",
}

REPORT_STATUS_LABELS: Dict[str, str] = {
    "GENERATED": "Généré (à valider)",
    "VALIDATED": "Validé par le jury",
    "NEEDS_COMPLEMENT": "Complément requis",
}


class InterviewEvaluateRequest(BaseModel):
    use_llm: bool = False
    force_recompute: bool = False


class InterviewReportReviewRequest(BaseModel):
    status: Literal["VALIDATED", "NEEDS_COMPLEMENT"]
    reviewer_comment: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("reviewer_comment")
    @classmethod
    def clean_comment(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CriterionScoreOut(BaseModel):
    criterion_id: int
    code: Optional[str] = None
    name: str
    max_score: float
    weight: float
    awarded_score: Optional[float] = None
    score_percent: Optional[float] = None
    rubric_level_label: Optional[str] = None
    attribution: str  # direct_link | inferred_from_session | none
    evaluated_turns_count: int
    unreliable_turns_count: int
    observation: str


class TurnEvaluationOut(BaseModel):
    turn_id: int
    question_order: int
    topic: Optional[str] = None
    difficulty: str
    question_type: str
    question_text: str
    candidate_answer_excerpt: Optional[str] = None
    answer_status: str
    max_score: float
    awarded_score: Optional[float] = None
    score_percent: Optional[float] = None
    reliability_status: ReliabilityStatus
    unreliable_reasons: List[str] = Field(default_factory=list)
    confidence: float
    matched_key_points: List[str] = Field(default_factory=list)
    missing_key_points: List[str] = Field(default_factory=list)
    feedback: str


class UnreliableTurnAlertOut(BaseModel):
    question_order: int
    topic: Optional[str] = None
    answer_status: str
    reliability_status: ReliabilityStatus
    unreliable_reasons: List[str] = Field(default_factory=list)
    candidate_answer_excerpt: Optional[str] = None
    message: str


class InterviewEvaluationReportOut(BaseModel):
    id: int
    session_id: int
    session_number: Optional[str] = None
    application_id: int
    application_number: Optional[str] = None
    program_id: int
    program_code: Optional[str] = None
    program_name: Optional[str] = None
    evaluation_method: EvaluationMethod
    status: ReportStatus
    status_label: str
    estimated_level: EstimatedLevel
    estimated_level_label: str
    overall_score_percent: Optional[float] = None
    evaluable_score_percent: Optional[float] = None
    reliability_rate_percent: float
    total_turns_count: int
    reliable_turns_count: int
    unreliable_turns_count: int
    requires_human_review: bool
    criterion_scores: List[CriterionScoreOut] = Field(default_factory=list)
    turn_evaluations: List[TurnEvaluationOut] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    unreliable_turns: List[UnreliableTurnAlertOut] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    summary_text: str
    reviewer_comment: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
