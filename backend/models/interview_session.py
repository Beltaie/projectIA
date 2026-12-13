"""SQLAlchemy ORM models for interactive interview sessions and sequential Q&A turns (SA-79)."""

from datetime import datetime
from typing import List, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class InteractiveInterviewSession(Base):
    """Stateful candidate interview session tracking question sequence and progression (SA-79)."""

    __tablename__ = "interview_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_number: Mapped[str] = mapped_column(String(36), unique=True, nullable=False, index=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    interview_slot_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("interview_slots.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(25), default="IN_PROGRESS", nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(10), default="FR", nullable=False)
    generation_mode: Mapped[str] = mapped_column(String(30), default="BANK_FIRST", nullable=False)
    total_questions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_question_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    answered_questions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    application: Mapped["Application"] = relationship("Application")
    candidate: Mapped["User"] = relationship("User")
    program: Mapped["Program"] = relationship("Program")
    interview_slot: Mapped[Optional["InterviewSlot"]] = relationship("InterviewSlot")
    turns: Mapped[List["InterviewSessionTurn"]] = relationship(
        "InterviewSessionTurn",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="InterviewSessionTurn.question_order",
    )

    __table_args__ = (
        CheckConstraint("status IN ('IN_PROGRESS', 'COMPLETED', 'CANCELLED')", name="chk_int_session_status"),
        CheckConstraint("language IN ('FR', 'EN', 'AR')", name="chk_int_session_language"),
        CheckConstraint(
            "generation_mode IN ('BANK_ONLY', 'BANK_FIRST', 'LLM_GENERATED')",
            name="chk_int_session_gen_mode",
        ),
        CheckConstraint("total_questions >= 0", name="chk_int_session_total_q"),
        CheckConstraint("current_question_order >= 0", name="chk_int_session_curr_order"),
        CheckConstraint("answered_questions >= 0", name="chk_int_session_answered_q"),
    )


class InterviewSessionTurn(Base):
    """Single ordered question posed during an interactive interview and the saved candidate reply."""

    __tablename__ = "interview_session_turns"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_order: Mapped[int] = mapped_column(Integer, nullable=False)
    bank_question_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("interview_questions.id", ondelete="SET NULL"), nullable=True
    )
    question_source: Mapped[str] = mapped_column(String(20), default="BANK", nullable=False)
    topic: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    difficulty: Mapped[str] = mapped_column(String(20), default="MEDIUM", nullable=False)
    question_type: Mapped[str] = mapped_column(String(30), default="TECHNICAL", nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    expected_reference_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expected_key_points: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    max_score: Mapped[float] = mapped_column(Numeric(5, 2), default=10.0, nullable=False)
    candidate_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    answer_status: Mapped[str] = mapped_column(String(20), default="ASKED", nullable=False)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now(), nullable=False)
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["InteractiveInterviewSession"] = relationship(
        "InteractiveInterviewSession", back_populates="turns"
    )
    bank_question: Mapped[Optional["InterviewQuestion"]] = relationship("InterviewQuestion")

    __table_args__ = (
        UniqueConstraint("session_id", "question_order", name="uq_interview_session_turn_order"),
        CheckConstraint("question_order >= 1", name="chk_int_turn_order"),
        CheckConstraint(
            "question_source IN ('BANK', 'LLM', 'ADAPTIVE_TEMPLATE')",
            name="chk_int_turn_source",
        ),
        CheckConstraint("difficulty IN ('EASY', 'MEDIUM', 'HARD')", name="chk_int_turn_difficulty"),
        CheckConstraint(
            "question_type IN ('TECHNICAL', 'MOTIVATION', 'GENERAL', 'CASE_STUDY')",
            name="chk_int_turn_type",
        ),
        CheckConstraint("max_score > 0 AND max_score <= 100", name="chk_int_turn_max_score"),
        CheckConstraint("answer_status IN ('ASKED', 'ANSWERED', 'SKIPPED')", name="chk_int_turn_status"),
    )
