"""ORM models for candidate equivalence dossiers, uploaded proofs, and extracted courses (SA-70)."""

from datetime import datetime
from typing import Any, List, Optional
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

EQUIVALENCE_DOSSIER_STATUSES = (
    "DRAFT",
    "SUBMITTED",
    "TO_REVIEW",
    "APPROVED",
    "REJECTED",
)
EQUIVALENCE_REPORT_STATUSES = ("TO_REVIEW", "APPROVED", "REJECTED")
EQUIVALENCE_STATUS_LABELS = {
    "DRAFT": "Brouillon",
    "SUBMITTED": "Soumis",
    "TO_REVIEW": "À examiner",
    "APPROVED": "Validé",
    "REJECTED": "Refusé",
}
EQUIVALENCE_DOCUMENT_KINDS = ("TRANSCRIPT", "COURSE_DESCRIPTION")
EXTRACTION_STATUSES = ("complete", "incomplete", "failed")


class EquivalenceDossier(Base):
    __tablename__ = "equivalence_dossiers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    dossier_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    academic_year: Mapped[str] = mapped_column(String(9), nullable=False)
    previous_institution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    previous_diploma: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    candidate_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    candidate: Mapped["User"] = relationship("User")
    target_program: Mapped["Program"] = relationship("Program")
    documents: Mapped[List["EquivalenceDocument"]] = relationship(
        "EquivalenceDocument",
        back_populates="dossier",
        cascade="all, delete-orphan",
        order_by="EquivalenceDocument.id",
    )
    courses: Mapped[List["EquivalenceCourse"]] = relationship(
        "EquivalenceCourse",
        back_populates="dossier",
        cascade="all, delete-orphan",
        order_by="EquivalenceCourse.id",
    )
    report: Mapped[Optional["EquivalenceReport"]] = relationship(
        "EquivalenceReport",
        back_populates="dossier",
        uselist=False,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'TO_REVIEW', 'APPROVED', 'REJECTED')",
            name="chk_eq_dossier_status",
        ),
    )


class EquivalenceDocument(Base):
    __tablename__ = "equivalence_documents"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    dossier_id: Mapped[int] = mapped_column(
        ForeignKey("equivalence_dossiers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_kind: Mapped[str] = mapped_column(String(25), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    extraction_status: Mapped[str] = mapped_column(String(20), nullable=False)
    extraction_warnings: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    extracted_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    dossier: Mapped["EquivalenceDossier"] = relationship("EquivalenceDossier", back_populates="documents")
    courses: Mapped[List["EquivalenceCourse"]] = relationship(
        "EquivalenceCourse",
        back_populates="source_document",
        order_by="EquivalenceCourse.id",
    )

    __table_args__ = (
        CheckConstraint(
            "document_kind IN ('TRANSCRIPT', 'COURSE_DESCRIPTION')",
            name="chk_eq_doc_kind",
        ),
        CheckConstraint("file_type IN ('pdf', 'docx')", name="chk_eq_doc_file_type"),
        CheckConstraint("size_bytes > 0", name="chk_eq_doc_size"),
        CheckConstraint(
            "extraction_status IN ('complete', 'incomplete', 'failed')",
            name="chk_eq_doc_extraction_status",
        ),
    )


class EquivalenceCourse(Base):
    __tablename__ = "equivalence_courses"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    dossier_id: Mapped[int] = mapped_column(
        ForeignKey("equivalence_dossiers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_document_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("equivalence_documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    semester: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    academic_year: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    credits: Mapped[Optional[float]] = mapped_column(Numeric(5, 2), nullable=True)
    hours_total: Mapped[Optional[float]] = mapped_column(Numeric(6, 2), nullable=True)
    hours_lecture: Mapped[Optional[float]] = mapped_column(Numeric(6, 2), nullable=True)
    hours_td_tp: Mapped[Optional[float]] = mapped_column(Numeric(6, 2), nullable=True)
    grade: Mapped[Optional[float]] = mapped_column(Numeric(6, 2), nullable=True)
    grade_scale: Mapped[Optional[float]] = mapped_column(Numeric(6, 2), nullable=True)
    grade_raw: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    competencies: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    is_verified_by_candidate: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extraction_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    dossier: Mapped["EquivalenceDossier"] = relationship("EquivalenceDossier", back_populates="courses")
    source_document: Mapped[Optional["EquivalenceDocument"]] = relationship(
        "EquivalenceDocument", back_populates="courses"
    )

    __table_args__ = (
        CheckConstraint("credits IS NULL OR (credits >= 0 AND credits <= 60)", name="chk_eq_course_credits"),
        CheckConstraint(
            "hours_total IS NULL OR (hours_total >= 0 AND hours_total <= 500)",
            name="chk_eq_course_hours_total",
        ),
        CheckConstraint("hours_lecture IS NULL OR hours_lecture >= 0", name="chk_eq_course_hours_cm"),
        CheckConstraint("hours_td_tp IS NULL OR hours_td_tp >= 0", name="chk_eq_course_hours_tdtp"),
        CheckConstraint("grade IS NULL OR grade >= 0", name="chk_eq_course_grade"),
        CheckConstraint("grade_scale IS NULL OR grade_scale > 0", name="chk_eq_course_grade_scale"),
        CheckConstraint(
            "extraction_confidence IS NULL OR (extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="chk_eq_course_confidence",
        ),
    )


class EquivalenceReport(Base):
    __tablename__ = "equivalence_reports"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    dossier_id: Mapped[int] = mapped_column(
        ForeignKey("equivalence_dossiers.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    target_program_id: Mapped[int] = mapped_column(
        ForeignKey("programs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    generated_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="TO_REVIEW", nullable=False, index=True)
    indicative_equivalence_rate: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    total_official_courses: Mapped[int] = mapped_column(Integer, nullable=False)
    matched_courses_count: Mapped[int] = mapped_column(Integer, nullable=False)
    partial_courses_count: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_courses_count: Mapped[int] = mapped_column(Integer, nullable=False)
    comparison_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    missing_courses_snapshot: Mapped[List[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    warnings: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    reviewer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    decision_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    dossier: Mapped["EquivalenceDossier"] = relationship("EquivalenceDossier", back_populates="report")
    target_program: Mapped["Program"] = relationship("Program")
    reviewer: Mapped[Optional["User"]] = relationship("User", foreign_keys=[reviewer_id])

    __table_args__ = (
        CheckConstraint(
            "status IN ('TO_REVIEW', 'APPROVED', 'REJECTED')",
            name="chk_eq_report_status",
        ),
        CheckConstraint(
            "indicative_equivalence_rate >= 0 AND indicative_equivalence_rate <= 100",
            name="chk_eq_report_rate",
        ),
    )
