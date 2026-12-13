"""SQLAlchemy ORM models for the interview question bank and evaluation criteria (SA-78)."""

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
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class InterviewEvaluationCriterion(Base):
    """Program-specific evaluation criterion and optional score rubric levels."""

    __tablename__ = "interview_evaluation_criteria"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    max_score: Mapped[float] = mapped_column(Numeric(5, 2), default=5.0, nullable=False)
    weight: Mapped[float] = mapped_column(Numeric(5, 2), default=1.0, nullable=False)
    rubric_levels: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    program: Mapped["Program"] = relationship("Program")
    created_by: Mapped[Optional["User"]] = relationship("User")
    question_links: Mapped[List["InterviewQuestionCriterion"]] = relationship(
        "InterviewQuestionCriterion",
        back_populates="criterion",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("program_id", "code", name="uq_interview_criterion_program_code"),
        CheckConstraint("max_score > 0 AND max_score <= 100", name="chk_interview_criterion_max_score"),
        CheckConstraint("weight > 0 AND weight <= 100", name="chk_interview_criterion_weight"),
        CheckConstraint("display_order >= 0", name="chk_interview_criterion_display_order"),
    )


class InterviewQuestion(Base):
    """Interview bank question with reference answer, difficulty, key points, and rubric."""

    __tablename__ = "interview_questions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    topic: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    reference_answer: Mapped[str] = mapped_column(Text, nullable=False)
    key_points: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    difficulty: Mapped[str] = mapped_column(String(20), default="MEDIUM", nullable=False)
    question_type: Mapped[str] = mapped_column(String(30), default="TECHNICAL", nullable=False)
    language: Mapped[str] = mapped_column(String(10), default="FR", nullable=False)
    max_score: Mapped[float] = mapped_column(Numeric(5, 2), default=10.0, nullable=False)
    expected_duration_minutes: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    evaluation_rubric: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    program: Mapped["Program"] = relationship("Program")
    created_by: Mapped[Optional["User"]] = relationship("User")
    criterion_links: Mapped[List["InterviewQuestionCriterion"]] = relationship(
        "InterviewQuestionCriterion",
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="InterviewQuestionCriterion.id",
    )

    __table_args__ = (
        CheckConstraint("difficulty IN ('EASY', 'MEDIUM', 'HARD')", name="chk_interview_question_difficulty"),
        CheckConstraint(
            "question_type IN ('TECHNICAL', 'MOTIVATION', 'GENERAL', 'CASE_STUDY')",
            name="chk_interview_question_type",
        ),
        CheckConstraint("language IN ('FR', 'EN', 'AR')", name="chk_interview_question_language"),
        CheckConstraint("max_score > 0 AND max_score <= 100", name="chk_interview_question_max_score"),
        CheckConstraint(
            "expected_duration_minutes IS NULL OR (expected_duration_minutes BETWEEN 1 AND 60)",
            name="chk_interview_question_duration",
        ),
    )


class InterviewQuestionCriterion(Base):
    """Association between an interview question and a program's evaluation criteria."""

    __tablename__ = "interview_question_criteria"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("interview_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    criterion_id: Mapped[int] = mapped_column(
        ForeignKey("interview_evaluation_criteria.id", ondelete="CASCADE"), nullable=False, index=True
    )
    weight: Mapped[float] = mapped_column(Numeric(5, 2), default=1.0, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    question: Mapped["InterviewQuestion"] = relationship("InterviewQuestion", back_populates="criterion_links")
    criterion: Mapped["InterviewEvaluationCriterion"] = relationship(
        "InterviewEvaluationCriterion", back_populates="question_links"
    )

    __table_args__ = (
        UniqueConstraint("question_id", "criterion_id", name="uq_question_criterion"),
        CheckConstraint("weight > 0 AND weight <= 100", name="chk_question_criterion_weight"),
    )
