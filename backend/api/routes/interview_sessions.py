"""REST API routes for interactive admission interviews (SA-79)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.interview_evaluation import (
    InterviewEvaluateRequest,
    InterviewEvaluationReportOut,
    InterviewReportReviewRequest,
)
from schemas.interview_session import (
    InteractiveAnswerRequest,
    InteractiveAnswerResponse,
    InteractiveInterviewDetailOut,
    InteractiveInterviewSessionSummaryOut,
    InteractiveInterviewStartRequest,
)
from services.auth_service import require_roles
from services.interview_evaluation_service import (
    evaluate_interview_session_and_generate_report,
    get_interview_evaluation_report,
    list_interview_evaluation_reports,
    review_interview_evaluation_report,
)
from services.interactive_interview_service import (
    cancel_interactive_interview,
    get_interactive_interview_detail,
    list_interactive_interviews_for_review,
    list_my_interactive_interviews,
    start_or_resume_interactive_interview,
    submit_interactive_answer,
)

router = APIRouter(prefix="/api/interactive-interviews", tags=["interactive-interviews"])

CANDIDATE_ROLES = ["CANDIDAT"]
MANAGER_ROLES = ["RESPONSABLE", "ADMINISTRATEUR"]
ALL_AUTH_ROLES = ["CANDIDAT", "RESPONSABLE", "ADMINISTRATEUR"]


@router.post("/start", response_model=InteractiveInterviewDetailOut)
async def start_interactive_interview(
    payload: InteractiveInterviewStartRequest,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Start a new interactive interview session or resume the active one for an eligible application."""
    return await start_or_resume_interactive_interview(db, current_user, payload)


@router.get("/me", response_model=List[InteractiveInterviewSessionSummaryOut])
def get_my_interactive_interviews(
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """List the authenticated candidate's interactive interview sessions and progression."""
    return list_my_interactive_interviews(db, current_user)


@router.get("", response_model=List[InteractiveInterviewSessionSummaryOut])
def list_interactive_interviews(
    application_id: Optional[int] = Query(None, ge=1, description="Filtrer par candidature"),
    status: Optional[str] = Query(None, description="Filtrer : IN_PROGRESS, COMPLETED, CANCELLED"),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """List interactive interview sessions within the manager's institution scope."""
    return list_interactive_interviews_for_review(
        db,
        current_user,
        application_id=application_id,
        status_filter=status,
    )


@router.get("/reports", response_model=List[InterviewEvaluationReportOut])
def list_evaluation_reports(
    program_id: Optional[int] = Query(None, ge=1, description="Filtrer par formation"),
    status: Optional[str] = Query(None, description="Filtrer : GENERATED, VALIDATED, NEEDS_COMPLEMENT"),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """List interview evaluation reports within the manager's institution scope (SA-80)."""
    return list_interview_evaluation_reports(
        db,
        current_user,
        program_id=program_id,
        status_filter=status,
    )


@router.get("/{session_id}", response_model=InteractiveInterviewDetailOut)
def get_interactive_interview(
    session_id: int,
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Retrieve progression and Q&A history for an interactive interview (hides reference answers from candidates)."""
    return get_interactive_interview_detail(db, session_id, current_user)


@router.post("/{session_id}/answer", response_model=InteractiveAnswerResponse)
async def post_interactive_answer(
    session_id: int,
    payload: InteractiveAnswerRequest,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Save the candidate's answer to the current question and advance to the next question or completion."""
    return await submit_interactive_answer(db, session_id, current_user, payload)


@router.post("/{session_id}/cancel", response_model=InteractiveInterviewSessionSummaryOut)
def post_cancel_interactive_interview(
    session_id: int,
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Cancel an in-progress interactive interview session."""
    return cancel_interactive_interview(db, session_id, current_user)


@router.post("/{session_id}/evaluate", response_model=InterviewEvaluationReportOut)
async def post_evaluate_interactive_interview(
    session_id: int,
    payload: Optional[InterviewEvaluateRequest] = None,
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Evaluate a completed interview against program criteria and persist its assessment report (SA-80)."""
    return await evaluate_interview_session_and_generate_report(
        db,
        session_id,
        current_user,
        payload or InterviewEvaluateRequest(),
    )


@router.get("/{session_id}/report", response_model=InterviewEvaluationReportOut)
def get_interactive_interview_report(
    session_id: int,
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Retrieve the persisted evaluation report for an interview session (SA-80)."""
    return get_interview_evaluation_report(db, session_id, current_user)


@router.post("/{session_id}/report/review", response_model=InterviewEvaluationReportOut)
def post_review_interactive_interview_report(
    session_id: int,
    payload: InterviewReportReviewRequest,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Record human jury review status and observations on an interview evaluation report (SA-80)."""
    return review_interview_evaluation_report(db, session_id, current_user, payload)
