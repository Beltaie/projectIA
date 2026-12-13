"""SQLAlchemy ORM model for interview answer evaluation reports (SA-80)."""

from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class InterviewEvaluationReport(Base):
    """Structured criterion-by-criterion assessment report for a completed interactive interview (SA-80)."""

    __tablename__ = "interview_evaluation_reports"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    evaluated_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    evaluation_method: Mapped[str] = mapped_column(String(30), default="DETERMINISTIC", nullable=False)
    status: Mapped[str] = mapped_column(String(25), default="GENERATED", nullable=False)
    estimated_level: Mapped[str] = mapped_column(String(30), nullable=False)
    overall_score_percent: Mapped[Optional[float]] = mapped_column(Numeric(5, 2), nullable=True)
    evaluable_score_percent: Mapped[Optional[float]] = mapped_column(Numeric(5, 2), nullable=True)
    reliability_rate_percent: Mapped[float] = mapped_column(Numeric(5, 2), default=0.0, nullable=False)
    total_turns_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reliable_turns_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unreliable_turns_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    criterion_scores: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    turn_evaluations: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    strengths: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    weaknesses: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    unreliable_turns: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    warnings: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    reviewer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewer_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    session: Mapped["InteractiveInterviewSession"] = relationship("InteractiveInterviewSession")
    application: Mapped["Application"] = relationship("Application")
    program: Mapped["Program"] = relationship("Program")
    reviewer: Mapped[Optional["User"]] = relationship("User", foreign_keys=[reviewer_id])

    __table_args__ = (
        CheckConstraint(
            "evaluation_method IN ('DETERMINISTIC', 'OLLAMA_LLM', 'HYBRID')",
            name="chk_int_eval_method",
        ),
        CheckConstraint(
            "status IN ('GENERATED', 'VALIDATED', 'NEEDS_COMPLEMENT')",
            name="chk_int_eval_status",
        ),
        CheckConstraint(
            "estimated_level IN ('INSUFFICIENT_DATA', 'BEGINNER', 'INTERMEDIATE', 'GOOD', 'EXCELLENT')",
            name="chk_int_eval_level",
        ),
        CheckConstraint(
            "overall_score_percent IS NULL OR (overall_score_percent >= 0 AND overall_score_percent <= 100)",
            name="chk_int_eval_overall",
        ),
        CheckConstraint(
            "evaluable_score_percent IS NULL OR (evaluable_score_percent >= 0 AND evaluable_score_percent <= 100)",
            name="chk_int_eval_evaluable",
        ),
        CheckConstraint(
            "reliability_rate_percent >= 0 AND reliability_rate_percent <= 100",
            name="chk_int_eval_reliability",
        ),
    )
