"""REST API routes for the interview question bank and grading criteria (SA-78)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.interview_bank import (
    InterviewBankSummaryOut,
    InterviewCriterionCreate,
    InterviewCriterionDeleteOut,
    InterviewCriterionOut,
    InterviewCriterionUpdate,
    InterviewQuestionCreate,
    InterviewQuestionDeleteOut,
    InterviewQuestionOut,
    InterviewQuestionUpdate,
)
from services.auth_service import require_roles
from services.interview_bank_service import (
    create_program_criterion,
    create_program_question,
    delete_criterion,
    delete_question,
    get_program_bank_summary,
    get_question_detail,
    list_program_criteria,
    list_program_questions,
    update_criterion,
    update_question,
)

router = APIRouter(prefix="/api/interview-bank", tags=["interview-bank"])

MANAGER_ROLES = ["RESPONSABLE", "ADMINISTRATEUR"]


# ---------------------------------------------------------------------------
# Evaluation criteria (per program)
# ---------------------------------------------------------------------------


@router.get("/programs/{program_id}/criteria", response_model=List[InterviewCriterionOut])
def get_program_criteria(
    program_id: int,
    active_only: bool = Query(True, description="Uniquement les critères actifs"),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """List grading criteria configured for an academic program."""
    return list_program_criteria(db, program_id, current_user, active_only=active_only)


@router.post(
    "/programs/{program_id}/criteria",
    response_model=InterviewCriterionOut,
    status_code=status.HTTP_201_CREATED,
)
def post_program_criterion(
    program_id: int,
    payload: InterviewCriterionCreate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Create a grading criterion (weight, max score, rubric levels) for a program."""
    return create_program_criterion(db, program_id, current_user, payload)


@router.patch("/criteria/{criterion_id}", response_model=InterviewCriterionOut)
def patch_criterion(
    criterion_id: int,
    payload: InterviewCriterionUpdate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Update an interview evaluation criterion."""
    return update_criterion(db, criterion_id, current_user, payload)


@router.delete("/criteria/{criterion_id}", response_model=InterviewCriterionDeleteOut)
def remove_criterion(
    criterion_id: int,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Delete an interview evaluation criterion."""
    deleted_id = delete_criterion(db, criterion_id, current_user)
    return InterviewCriterionDeleteOut(deleted_criterion_id=deleted_id)


# ---------------------------------------------------------------------------
# Question bank (questions, reference answers, difficulties, criteria links)
# ---------------------------------------------------------------------------


@router.get("/programs/{program_id}/questions", response_model=List[InterviewQuestionOut])
def get_program_questions(
    program_id: int,
    difficulty: Optional[str] = Query(None, description="Filtrer : EASY, MEDIUM, HARD"),
    question_type: Optional[str] = Query(None, description="Filtrer : TECHNICAL, MOTIVATION, GENERAL, CASE_STUDY"),
    language: Optional[str] = Query(None, description="Filtrer : FR, EN, AR"),
    topic: Optional[str] = Query(None, description="Filtrer par thème"),
    active_only: bool = Query(True, description="Uniquement les questions actives"),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """List interview bank questions (including reference answers and linked criteria) for a program."""
    return list_program_questions(
        db,
        program_id,
        current_user,
        difficulty=difficulty,
        question_type=question_type,
        language=language,
        topic=topic,
        active_only=active_only,
    )


@router.post(
    "/programs/{program_id}/questions",
    response_model=InterviewQuestionOut,
    status_code=status.HTTP_201_CREATED,
)
def post_program_question(
    program_id: int,
    payload: InterviewQuestionCreate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Create a question with reference answer, key points, difficulty, and optional grading criteria links."""
    return create_program_question(db, program_id, current_user, payload)


@router.get("/questions/{question_id}", response_model=InterviewQuestionOut)
def get_question(
    question_id: int,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Retrieve one interview question with its reference answer and linked grading criteria."""
    return get_question_detail(db, question_id, current_user)


@router.patch("/questions/{question_id}", response_model=InterviewQuestionOut)
def patch_question(
    question_id: int,
    payload: InterviewQuestionUpdate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Update an interview question, reference answer, difficulty, or criterion links."""
    return update_question(db, question_id, current_user, payload)


@router.delete("/questions/{question_id}", response_model=InterviewQuestionDeleteOut)
def remove_question(
    question_id: int,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Delete a question from the interview bank."""
    deleted_id = delete_question(db, question_id, current_user)
    return InterviewQuestionDeleteOut(deleted_question_id=deleted_id)


# ---------------------------------------------------------------------------
# Summary & readiness overview
# ---------------------------------------------------------------------------


@router.get("/programs/{program_id}/summary", response_model=InterviewBankSummaryOut)
def get_bank_summary(
    program_id: int,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Return summary counts by difficulty/type/language, active criteria, and interview readiness."""
    return get_program_bank_summary(db, program_id, current_user)
