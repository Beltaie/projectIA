from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.errors import AppError
from database import get_db
from models.chat import ChatSession
from models.qcm import QuizSubmission
from models.user import User
from schemas.qcm import QCMResult, QCMSubmit
from services.auth_service import get_optional_current_user
from services.qcm_service import QCMOrientationService, active_programs_with_institution

router = APIRouter(prefix="/api/qcm", tags=["Orientation QCM"])


@router.post("/submit", response_model=QCMResult)
def submit_qcm(
    payload: QCMSubmit,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    if current_user is not None and current_user.role != "CANDIDAT":
        raise AppError("Accès réservé aux candidats", status_code=403, code="qcm_forbidden")

    if payload.session_id is not None:
        try:
            session_uuid = UUID(payload.session_id)
        except ValueError as exc:
            raise AppError("Session introuvable", status_code=404, code="session_not_found") from exc
        session = db.scalar(select(ChatSession).where(ChatSession.id == session_uuid))
        if session is None:
            raise AppError("Session introuvable", status_code=404, code="session_not_found")
        if session.user_id is not None and (current_user is None or session.user_id != current_user.id):
            raise AppError("Accès refusé à cette session", status_code=403, code="session_forbidden")
        if session.user_id is None:
            created_at = session.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - created_at >= timedelta(hours=24):
                raise AppError("Cette session visiteur a expiré", status_code=410, code="session_expired")

    programs = active_programs_with_institution(db)
    recommendations = QCMOrientationService(programs=programs).predict_orientation(
        payload.bac_section,
        payload.bac_average,
        payload.answers,
        score_logique_code=payload.score_logique_code,
        score_business_finance=payload.score_business_finance,
        score_sante_biologie=payload.score_sante_biologie,
        score_creativite_design=payload.score_creativite_design,
        score_ingenierie_meca_civil=payload.score_ingenierie_meca_civil,
        budget_annuel=payload.budget_annuel,
    )
    answers_json = {
        **payload.answers,
        "score_logique_code": payload.score_logique_code,
        "score_business_finance": payload.score_business_finance,
        "score_sante_biologie": payload.score_sante_biologie,
        "score_creativite_design": payload.score_creativite_design,
        "score_ingenierie_meca_civil": payload.score_ingenierie_meca_civil,
        "budget_annuel": payload.budget_annuel,
    }
    submission = QuizSubmission(
        user_id=current_user.id if current_user is not None else None,
        session_id=UUID(payload.session_id) if payload.session_id is not None else None,
        bac_section=payload.bac_section,
        bac_average=payload.bac_average,
        answers_json=answers_json,
        recommended_programs_json=recommendations,
    )
    db.add(submission)
    db.commit()
    db.refresh(submission)
    return QCMResult(submission_id=submission.id, recommended_programs=recommendations)
