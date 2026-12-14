"""Pydantic v2 schemas for interactive interview sessions and Q&A progression (SA-79)."""

from datetime import datetime
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from schemas.interview_bank import QuestionLanguage, normalize_language

GenerationMode = Literal["BANK_ONLY", "BANK_FIRST", "LLM_GENERATED"]
SessionStatus = Literal["IN_PROGRESS", "COMPLETED", "CANCELLED"]
QuestionSource = Literal["BANK", "LLM", "ADAPTIVE_TEMPLATE"]
AnswerStatus = Literal["ASKED", "ANSWERED", "SKIPPED"]

SESSION_STATUS_LABELS = {
    "IN_PROGRESS": "En cours",
    "COMPLETED": "Terminé",
    "CANCELLED": "Annulé",
}


class InteractiveInterviewStartRequest(BaseModel):
    application_id: Optional[int] = Field(default=None, ge=1)
    interview_slot_id: Optional[int] = Field(default=None, ge=1)
    total_questions: int = Field(default=5, ge=1, le=15)
    generation_mode: GenerationMode = "BANK_FIRST"
    language: QuestionLanguage = "FR"
    use_llm: bool = False

    @model_validator(mode="before")
    @classmethod
    def normalize_inputs(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        copied = dict(data)
        if isinstance(copied.get("language"), str):
            copied["language"] = normalize_language(copied["language"])
        return copied


class InteractiveAnswerRequest(BaseModel):
    answer_text: Optional[str] = Field(default=None, max_length=6000)
    skip: bool = False
    use_llm: bool = False

    @model_validator(mode="after")
    def validate_answer_present(self) -> "InteractiveAnswerRequest":
        cleaned = (self.answer_text or "").strip()
        if not self.skip and not cleaned:
            raise ValueError(
                "Veuillez fournir votre réponse ou passer la question (skip=true)."
            )
        self.answer_text = cleaned or None
        return self


class InterviewTurnOut(BaseModel):
    id: int
    question_order: int
    bank_question_id: Optional[int] = None
    question_source: QuestionSource
    topic: Optional[str] = None
    difficulty: str
    difficulty_label: str
    question_type: str
    question_type_label: str
    question_text: str
    max_score: float
    candidate_answer: Optional[str] = None
    answer_status: AnswerStatus
    asked_at: datetime
    answered_at: Optional[datetime] = None
    # Hidden for CANDIDAT, visible for RESPONSABLE / ADMINISTRATEUR (SA-80 handoff).
    expected_reference_answer: Optional[str] = None
    expected_key_points: List[str] = Field(default_factory=list)


class InteractiveInterviewSessionSummaryOut(BaseModel):
    id: int
    session_number: str
    application_id: int
    application_number: Optional[str] = None
    program_id: int
    program_code: Optional[str] = None
    program_name: Optional[str] = None
    interview_slot_id: Optional[int] = None
    status: SessionStatus
    status_label: str
    language: QuestionLanguage
    generation_mode: GenerationMode
    total_questions: int
    current_question_order: int
    answered_questions: int
    progress_percent: float
    started_at: datetime
    completed_at: Optional[datetime] = None


class InteractiveInterviewDetailOut(BaseModel):
    session: InteractiveInterviewSessionSummaryOut
    resumed: bool = False
    current_question: Optional[InterviewTurnOut] = None
    turns: List[InterviewTurnOut] = Field(default_factory=list)


class InteractiveAnswerResponse(BaseModel):
    session: InteractiveInterviewSessionSummaryOut
    saved_turn: InterviewTurnOut
    next_question: Optional[InterviewTurnOut] = None
    completed: bool = False
