"""Business logic for candidate pre-registration and applications (SA-74)."""

from datetime import datetime, timezone
from typing import List, Optional
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from models.application import Application, ApplicationReview
from models.catalog import Program
from models.user import CandidateProfile, User
from schemas.application import (
    APPLICATION_STATUS_LABELS,
    ApplicationCandidateSnapshotOut,
    ApplicationCreate,
    ApplicationOut,
    ApplicationProgramSummaryOut,
    ApplicationStatusUpdate,
    ApplicationUpdate,
)

_EDITABLE_CANDIDATE_STATUSES = {"DRAFT"}
_CANCELLABLE_STATUSES = {"DRAFT", "SUBMITTED", "UNDER_REVIEW", "INTERVIEW_REQUIRED", "WAITLISTED"}
_REVIEW_DECISION_STATUSES = {"ACCEPTED", "REJECTED", "INTERVIEW_REQUIRED", "WAITLISTED"}


def _load_application(db: Session, application_id: int) -> Optional[Application]:
    stmt = (
        select(Application)
        .options(
            selectinload(Application.candidate).selectinload(User.profile),
            selectinload(Application.program).selectinload(Program.institution),
        )
        .where(Application.id == application_id)
    )
    return db.scalar(stmt)


def _ensure_active_program(db: Session, program_id: int) -> Program:
    program = db.scalar(
        select(Program)
        .options(selectinload(Program.institution))
        .where(Program.id == program_id)
    )
    if program is None:
        raise AppError("Formation introuvable.", status_code=404, code="program_not_found")
    if not program.is_active:
        raise AppError("Cette formation n'est plus active.", status_code=400, code="inactive_program")
    return program


def compute_missing_required_fields(
    user: User,
    profile: Optional[CandidateProfile],
    program: Optional[Program],
) -> List[str]:
    """Identify mandatory candidate/program fields required before submission."""
    missing: List[str] = []
    if not (user.first_name or "").strip():
        missing.append("first_name")
    if not (user.last_name or "").strip():
        missing.append("last_name")
    if not (user.phone or "").strip():
        missing.append("phone")
    if profile is None or not (profile.bac_type or "").strip():
        missing.append("bac_type")
    if profile is None or profile.bac_year is None:
        missing.append("bac_year")
    if profile is None or profile.bac_average is None:
        missing.append("bac_average")
    if profile is None or not (profile.current_level or "").strip():
        missing.append("current_level")
    if program is None or not program.is_active:
        missing.append("program_id")
    return missing


def _compute_confidence_score(profile: CandidateProfile) -> int:
    score = 10
    for val in (
        profile.bac_type,
        profile.bac_year,
        profile.bac_average,
        profile.current_level,
        profile.target_campus,
        profile.career_objective,
    ):
        if val is not None and str(val).strip():
            score += 15
    return min(100, score)


def _sync_candidate_information(
    db: Session,
    candidate: User,
    payload: ApplicationCreate | ApplicationUpdate,
) -> CandidateProfile:
    fields_set = payload.model_fields_set
    if "first_name" in fields_set:
        if not payload.first_name:
            raise AppError("Le prénom ne peut pas être vide.", status_code=400, code="invalid_first_name")
        candidate.first_name = payload.first_name
    if "last_name" in fields_set:
        if not payload.last_name:
            raise AppError("Le nom ne peut pas être vide.", status_code=400, code="invalid_last_name")
        candidate.last_name = payload.last_name
    if "phone" in fields_set:
        candidate.phone = payload.phone

    profile = db.scalar(select(CandidateProfile).where(CandidateProfile.user_id == candidate.id))
    if profile is None:
        profile = CandidateProfile(user_id=candidate.id)
        db.add(profile)

    for attr in (
        "bac_type",
        "bac_year",
        "bac_average",
        "current_level",
        "target_campus",
        "career_objective",
    ):
        if attr in fields_set:
            setattr(profile, attr, getattr(payload, attr))

    profile.confidence_score = _compute_confidence_score(profile)
    return profile


def serialize_application(
    application: Application,
    *,
    profile_override: Optional[CandidateProfile] = None,
) -> ApplicationOut:
    candidate = application.candidate
    profile = profile_override if profile_override is not None else candidate.profile
    program = application.program
    missing = compute_missing_required_fields(candidate, profile, program)

    return ApplicationOut(
        id=application.id,
        application_number=application.application_number,
        candidate_id=application.candidate_id,
        program_id=application.program_id,
        academic_year=application.academic_year,
        status=application.status,
        status_label=APPLICATION_STATUS_LABELS.get(application.status, application.status),
        motivation_text=application.motivation_text,
        qcm_score=float(application.qcm_score) if application.qcm_score is not None else None,
        qcm_completed_at=application.qcm_completed_at,
        submitted_at=application.submitted_at,
        created_at=application.created_at,
        updated_at=application.updated_at,
        missing_required_fields=missing,
        is_ready_to_submit=len(missing) == 0,
        candidate=ApplicationCandidateSnapshotOut(
            user_id=candidate.id,
            email=candidate.email,
            first_name=candidate.first_name,
            last_name=candidate.last_name,
            phone=candidate.phone,
            bac_type=profile.bac_type if profile else None,
            bac_year=profile.bac_year if profile else None,
            bac_average=(
                float(profile.bac_average) if profile and profile.bac_average is not None else None
            ),
            current_level=profile.current_level if profile else None,
            target_campus=profile.target_campus if profile else None,
            career_objective=profile.career_objective if profile else None,
        ),
        program=ApplicationProgramSummaryOut(
            id=program.id,
            code=program.code,
            name_fr=program.name_fr,
            track=program.track,
            institution_id=program.institution_id,
            institution_code=program.institution.code if program.institution else None,
        ),
    )


def _get_owned_application(
    db: Session,
    application_id: int,
    candidate: User,
    *,
    require_editable: bool = False,
) -> Application:
    app = _load_application(db, application_id)
    if app is None:
        raise AppError("Préinscription introuvable.", status_code=404, code="application_not_found")
    if app.candidate_id != candidate.id:
        raise AppError("Accès refusé à cette préinscription.", status_code=403, code="application_forbidden")
    if require_editable and app.status not in _EDITABLE_CANDIDATE_STATUSES:
        raise AppError(
            "Cette préinscription a déjà été soumise ou clôturée et ne peut plus être modifiée.",
            status_code=409,
            code="application_locked",
        )
    return app


def create_application(
    db: Session,
    candidate: User,
    payload: ApplicationCreate,
) -> ApplicationOut:
    """Create a draft application or submit directly when all mandatory fields are present."""
    program = _ensure_active_program(db, payload.program_id)

    existing = db.scalar(
        select(Application).where(
            Application.candidate_id == candidate.id,
            Application.program_id == payload.program_id,
            Application.academic_year == payload.academic_year,
        )
    )
    if existing is not None and existing.status != "CANCELLED":
        raise AppError(
            f"Une préinscription existe déjà pour cette formation ({existing.application_number}).",
            status_code=409,
            code="application_already_exists",
        )

    profile = _sync_candidate_information(db, candidate, payload)
    if payload.submit:
        missing = compute_missing_required_fields(candidate, profile, program)
        if missing:
            db.rollback()
            raise AppError(
                "Veuillez compléter tous les champs obligatoires avant de soumettre votre préinscription.",
                status_code=400,
                code="missing_required_fields",
                details={"missing_fields": missing},
            )

    now = datetime.now(timezone.utc)
    target_status = "SUBMITTED" if payload.submit else "DRAFT"
    app_number = f"APP-{payload.academic_year[:4]}-{uuid4().hex[:6].upper()}"

    if existing is not None and existing.status == "CANCELLED":
        application = existing
        application.application_number = app_number
        application.status = target_status
        application.motivation_text = payload.motivation_text
        application.submitted_at = now if payload.submit else None
    else:
        application = Application(
            application_number=app_number,
            candidate_id=candidate.id,
            program_id=payload.program_id,
            academic_year=payload.academic_year,
            status=target_status,
            motivation_text=payload.motivation_text,
            submitted_at=now if payload.submit else None,
        )
        db.add(application)

    db.commit()
    loaded = _load_application(db, application.id)
    assert loaded is not None
    return serialize_application(loaded)


def update_application(
    db: Session,
    application_id: int,
    candidate: User,
    payload: ApplicationUpdate,
) -> ApplicationOut:
    """Update candidate details, program selection, or notes while application is a DRAFT."""
    application = _get_owned_application(db, application_id, candidate, require_editable=True)
    fields_set = payload.model_fields_set

    new_program_id = application.program_id
    new_academic_year = application.academic_year

    if "program_id" in fields_set:
        if payload.program_id is None:
            raise AppError("La formation choisie ne peut pas être vide.", status_code=400, code="invalid_program")
        _ensure_active_program(db, payload.program_id)
        new_program_id = payload.program_id
    if "academic_year" in fields_set:
        if payload.academic_year is None:
            raise AppError(
                "L'année universitaire ne peut pas être vide.",
                status_code=400,
                code="invalid_academic_year",
            )
        new_academic_year = payload.academic_year

    if new_program_id != application.program_id or new_academic_year != application.academic_year:
        conflict = db.scalar(
            select(Application).where(
                Application.candidate_id == candidate.id,
                Application.program_id == new_program_id,
                Application.academic_year == new_academic_year,
                Application.id != application.id,
            )
        )
        if conflict is not None:
            raise AppError(
                f"Une autre préinscription existe déjà pour ce programme et cette année ({conflict.application_number}).",
                status_code=409,
                code="application_already_exists",
            )
        application.program_id = new_program_id
        application.academic_year = new_academic_year

    if "motivation_text" in fields_set:
        application.motivation_text = payload.motivation_text

    _sync_candidate_information(db, candidate, payload)
    db.commit()
    loaded = _load_application(db, application.id)
    assert loaded is not None
    return serialize_application(loaded)


def submit_application(
    db: Session,
    application_id: int,
    candidate: User,
) -> ApplicationOut:
    """Verify all mandatory fields and transition a DRAFT application to SUBMITTED."""
    application = _get_owned_application(db, application_id, candidate, require_editable=True)
    if not application.program.is_active:
        raise AppError("La formation sélectionnée n'est plus active.", status_code=400, code="inactive_program")

    profile = application.candidate.profile
    missing = compute_missing_required_fields(application.candidate, profile, application.program)
    if missing:
        raise AppError(
            "Veuillez compléter tous les champs obligatoires avant de soumettre votre préinscription.",
            status_code=400,
            code="missing_required_fields",
            details={"missing_fields": missing},
        )

    application.status = "SUBMITTED"
    application.submitted_at = datetime.now(timezone.utc)
    db.commit()
    loaded = _load_application(db, application.id)
    assert loaded is not None
    return serialize_application(loaded)


def delete_draft_application(
    db: Session,
    application_id: int,
    candidate: User,
) -> int:
    """Delete a DRAFT application belonging to the authenticated candidate."""
    application = _get_owned_application(db, application_id, candidate, require_editable=True)
    db.delete(application)
    db.commit()
    return application_id


def cancel_application(
    db: Session,
    application_id: int,
    candidate: User,
) -> ApplicationOut:
    """Cancel an active application before final acceptance/rejection."""
    application = _get_owned_application(db, application_id, candidate, require_editable=False)
    if application.status not in _CANCELLABLE_STATUSES:
        raise AppError(
            "Cette préinscription ne peut plus être annulée dans son statut actuel.",
            status_code=409,
            code="application_locked",
        )
    application.status = "CANCELLED"
    db.commit()
    loaded = _load_application(db, application.id)
    assert loaded is not None
    return serialize_application(loaded)


def list_my_applications(
    db: Session,
    candidate: User,
    *,
    status_filter: Optional[str] = None,
    academic_year: Optional[str] = None,
) -> List[ApplicationOut]:
    stmt = (
        select(Application)
        .options(
            selectinload(Application.candidate).selectinload(User.profile),
            selectinload(Application.program).selectinload(Program.institution),
        )
        .where(Application.candidate_id == candidate.id)
    )
    if status_filter:
        stmt = stmt.where(Application.status == status_filter)
    if academic_year:
        stmt = stmt.where(Application.academic_year == academic_year)

    apps = list(
        db.scalars(stmt.order_by(Application.created_at.desc(), Application.id.desc())).all()
    )
    return [serialize_application(app) for app in apps]


def get_application_detail(
    db: Session,
    application_id: int,
    actor: User,
) -> ApplicationOut:
    app = _load_application(db, application_id)
    if app is None:
        raise AppError("Préinscription introuvable.", status_code=404, code="application_not_found")
    if actor.role == "CANDIDAT":
        if app.candidate_id != actor.id:
            raise AppError("Accès refusé à cette préinscription.", status_code=403, code="application_forbidden")
        return serialize_application(app)

    if actor.role == "RESPONSABLE" and actor.institution_id != app.program.institution_id:
        raise AppError(
            "Accès refusé. Vous ne pouvez consulter que les préinscriptions de votre institution.",
            status_code=403,
            code="forbidden_institution",
        )
    if app.status == "DRAFT":
        raise AppError(
            "Ce brouillon n'a pas encore été soumis par le candidat.",
            status_code=409,
            code="application_not_submitted",
        )
    return serialize_application(app)


def list_applications_for_review(
    db: Session,
    reviewer: User,
    *,
    status_filter: Optional[str] = None,
    program_id: Optional[int] = None,
) -> List[ApplicationOut]:
    stmt = (
        select(Application)
        .join(Program, Application.program_id == Program.id)
        .options(
            selectinload(Application.candidate).selectinload(User.profile),
            selectinload(Application.program).selectinload(Program.institution),
        )
        .where(Application.status != "DRAFT")
    )
    if reviewer.role == "RESPONSABLE":
        stmt = stmt.where(Program.institution_id == reviewer.institution_id)
    if status_filter:
        stmt = stmt.where(Application.status == status_filter)
    if program_id is not None:
        stmt = stmt.where(Application.program_id == program_id)

    apps = list(
        db.scalars(stmt.order_by(Application.updated_at.desc(), Application.id.desc())).all()
    )
    return [serialize_application(app) for app in apps]


def update_application_status(
    db: Session,
    application_id: int,
    reviewer: User,
    payload: ApplicationStatusUpdate,
) -> ApplicationOut:
    app = _load_application(db, application_id)
    if app is None:
        raise AppError("Préinscription introuvable.", status_code=404, code="application_not_found")
    if reviewer.role == "RESPONSABLE" and reviewer.institution_id != app.program.institution_id:
        raise AppError(
            "Accès refusé. Vous ne pouvez traiter que les dossiers de votre institution.",
            status_code=403,
            code="forbidden_institution",
        )
    if app.status in {"DRAFT", "CANCELLED"}:
        raise AppError(
            "Seule une préinscription soumise et active peut changer de statut d'instruction.",
            status_code=409,
            code="application_not_submitted",
        )

    app.status = payload.status
    if payload.status in _REVIEW_DECISION_STATUSES:
        db.add(
            ApplicationReview(
                application_id=app.id,
                reviewer_id=reviewer.id,
                decision=payload.status,
                comments=payload.comments,
                score=payload.score,
            )
        )
    db.commit()
    loaded = _load_application(db, app.id)
    assert loaded is not None
    return serialize_application(loaded)


def upsert_agent_preregistration(
    db: Session,
    candidate: User,
    payload: dict,
) -> tuple[Application, Program, str]:
    """Create or submit an application from an explicitly confirmed agent action (SA-76).

    Updates any candidate contact/academic details gathered during the dialog,
    handles DRAFT vs SUBMITTED mode, and avoids duplicating existing active dossiers.
    Returns (application, program, outcome) where outcome is 'confirmed' or 'already_exists'.
    """
    program_id = int(payload["program_id"])
    academic_year = str(payload["academic_year"])
    save_as_draft = bool(payload.get("save_as_draft", False))

    program = _ensure_active_program(db, program_id)

    update_kwargs = {}
    for key in (
        "first_name",
        "last_name",
        "phone",
        "bac_type",
        "bac_year",
        "bac_average",
        "current_level",
        "target_campus",
        "career_objective",
        "motivation_text",
    ):
        if payload.get(key) not in (None, ""):
            update_kwargs[key] = payload[key]
    if update_kwargs:
        _sync_candidate_information(db, candidate, ApplicationUpdate(**update_kwargs))

    existing = db.scalar(
        select(Application).where(
            Application.candidate_id == candidate.id,
            Application.program_id == program_id,
            Application.academic_year == academic_year,
        )
    )
    now = datetime.now(timezone.utc)

    if existing is not None and existing.status != "CANCELLED":
        if existing.status == "DRAFT" and not save_as_draft:
            if payload.get("motivation_text"):
                existing.motivation_text = payload["motivation_text"]
            existing.status = "SUBMITTED"
            existing.submitted_at = now
            db.flush()
            return existing, program, "confirmed"
        db.flush()
        return existing, program, "already_exists"

    target_status = "DRAFT" if save_as_draft else "SUBMITTED"
    app_number = f"APP-{academic_year[:4]}-{uuid4().hex[:6].upper()}"
    if existing is not None and existing.status == "CANCELLED":
        application = existing
        application.application_number = app_number
        application.status = target_status
        application.motivation_text = payload.get("motivation_text")
        application.submitted_at = None if save_as_draft else now
    else:
        application = Application(
            application_number=app_number,
            candidate_id=candidate.id,
            program_id=program_id,
            academic_year=academic_year,
            status=target_status,
            motivation_text=payload.get("motivation_text"),
            submitted_at=None if save_as_draft else now,
        )
        db.add(application)

    db.flush()
    return application, program, "confirmed"
