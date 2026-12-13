"""Business service for interview slots and atomic appointment confirmation (SA-75)."""

from datetime import datetime, timedelta, timezone
from typing import List, Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from models.application import Application, InterviewSlot
from models.catalog import Institution, Program
from models.user import User
from schemas.interview import (
    INTERVIEW_STATUS_LABELS,
    InterviewConfirmRequest,
    InterviewDirectScheduleCreate,
    InterviewSlotBulkCreate,
    InterviewSlotCreate,
    InterviewSlotOut,
    InterviewSlotUpdate,
)

_ACTIVE_INTERVIEW_STATUSES = {"SCHEDULED", "CONFIRMED"}
_ELIGIBLE_APPLICATION_STATUSES = {
    "SUBMITTED",
    "UNDER_REVIEW",
    "INTERVIEW_REQUIRED",
    "WAITLISTED",
}
_INTERVIEWER_ROLES = {"RESPONSABLE", "ADMINISTRATEUR"}


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _load_slot(db: Session, slot_id: int) -> Optional[InterviewSlot]:
    stmt = (
        select(InterviewSlot)
        .options(
            selectinload(InterviewSlot.application).selectinload(Application.program),
            selectinload(InterviewSlot.interviewer),
            selectinload(InterviewSlot.institution),
        )
        .where(InterviewSlot.id == slot_id)
    )
    return db.scalar(stmt)


def serialize_slot(
    slot: InterviewSlot,
    *,
    viewer: Optional[User] = None,
) -> InterviewSlotOut:
    start_utc = _as_utc(slot.scheduled_at)
    ends_utc = start_utc + timedelta(minutes=slot.duration_minutes)
    is_reserved = slot.application_id is not None or slot.status in {
        "SCHEDULED",
        "CONFIRMED",
        "COMPLETED",
        "NO_SHOW",
    }

    hide_foreign_candidate_details = (
        viewer is not None
        and viewer.role == "CANDIDAT"
        and slot.application is not None
        and slot.application.candidate_id != viewer.id
    )

    app_id = None if hide_foreign_candidate_details else slot.application_id
    app_number = (
        None
        if hide_foreign_candidate_details or slot.application is None
        else slot.application.application_number
    )
    prog_id = (
        None
        if hide_foreign_candidate_details or slot.application is None
        else slot.application.program_id
    )
    prog_name = (
        None
        if hide_foreign_candidate_details or slot.application is None or slot.application.program is None
        else slot.application.program.name_fr
    )
    notes = None if hide_foreign_candidate_details else slot.interview_notes
    interviewer_name = (
        f"{slot.interviewer.first_name} {slot.interviewer.last_name}".strip()
        if slot.interviewer is not None
        else None
    )

    return InterviewSlotOut(
        id=slot.id,
        application_id=app_id,
        application_number=app_number,
        program_id=prog_id,
        program_name=prog_name,
        interviewer_id=slot.interviewer_id,
        interviewer_name=interviewer_name,
        institution_id=slot.institution_id,
        institution_code=slot.institution.code if slot.institution else None,
        scheduled_at=start_utc,
        ends_at=ends_utc,
        duration_minutes=slot.duration_minutes,
        modality=slot.modality,
        location_or_link=None if hide_foreign_candidate_details else slot.location_or_link,
        status=slot.status,
        status_label=INTERVIEW_STATUS_LABELS.get(slot.status, slot.status),
        is_reserved=is_reserved,
        interview_notes=notes,
        booked_at=_as_utc(slot.booked_at) if slot.booked_at is not None else None,
        created_at=_as_utc(slot.created_at),
    )


def _resolve_interviewer_and_institution(
    db: Session,
    actor: User,
    requested_interviewer_id: Optional[UUID],
    requested_institution_id: Optional[int],
) -> tuple[User, Optional[int]]:
    interviewer_id = requested_interviewer_id or actor.id
    interviewer = db.get(User, interviewer_id)
    if interviewer is None or not interviewer.is_active:
        raise AppError("Interviewer introuvable ou inactif.", status_code=404, code="interviewer_not_found")
    if interviewer.role not in _INTERVIEWER_ROLES:
        raise AppError(
            "L'interviewer doit avoir le rôle RESPONSABLE ou ADMINISTRATEUR.",
            status_code=400,
            code="invalid_interviewer_role",
        )

    if requested_institution_id is not None and db.get(Institution, requested_institution_id) is None:
        raise AppError("Institution introuvable.", status_code=404, code="institution_not_found")

    resolved_inst_id = (
        requested_institution_id
        if requested_institution_id is not None
        else (interviewer.institution_id or actor.institution_id)
    )

    if actor.role == "RESPONSABLE":
        if requested_institution_id is not None and requested_institution_id != actor.institution_id:
            raise AppError(
                "Accès refusé. Vous ne pouvez gérer que les créneaux de votre institution.",
                status_code=403,
                code="forbidden_institution",
            )
        if interviewer.role == "RESPONSABLE" and interviewer.institution_id != actor.institution_id:
            raise AppError(
                "Accès refusé. Cet interviewer appartient à une autre institution.",
                status_code=403,
                code="forbidden_institution",
            )
        resolved_inst_id = actor.institution_id

    return interviewer, resolved_inst_id


def _ensure_no_interviewer_overlap(
    db: Session,
    interviewer_id: UUID,
    start_utc: datetime,
    duration_minutes: int,
    *,
    exclude_slot_id: Optional[int] = None,
) -> None:
    end_utc = start_utc + timedelta(minutes=duration_minutes)
    existing_slots = list(
        db.scalars(
            select(InterviewSlot).where(
                InterviewSlot.interviewer_id == interviewer_id,
                InterviewSlot.status != "CANCELLED",
            )
        ).all()
    )
    for existing in existing_slots:
        if exclude_slot_id is not None and existing.id == exclude_slot_id:
            continue
        ex_start = _as_utc(existing.scheduled_at)
        ex_end = ex_start + timedelta(minutes=existing.duration_minutes)
        if ex_start < end_utc and ex_end > start_utc:
            raise AppError(
                "Un autre créneau existe déjà sur cette plage horaire pour cet interviewer.",
                status_code=409,
                code="slot_time_conflict",
            )


def _create_slot_record(
    db: Session,
    actor: User,
    payload: InterviewSlotCreate,
    *,
    now: datetime,
) -> InterviewSlot:
    start_utc = _as_utc(payload.scheduled_at)
    if start_utc <= now:
        raise AppError(
            "La date du créneau doit être dans le futur.",
            status_code=400,
            code="slot_in_past",
        )

    interviewer, institution_id = _resolve_interviewer_and_institution(
        db,
        actor,
        payload.interviewer_id,
        payload.institution_id,
    )
    _ensure_no_interviewer_overlap(db, interviewer.id, start_utc, payload.duration_minutes)

    slot = InterviewSlot(
        application_id=None,
        interviewer_id=interviewer.id,
        institution_id=institution_id,
        scheduled_at=start_utc,
        duration_minutes=payload.duration_minutes,
        modality=payload.modality,
        location_or_link=payload.location_or_link,
        status="AVAILABLE",
    )
    db.add(slot)
    db.flush()
    return slot


def create_available_slot(
    db: Session,
    actor: User,
    payload: InterviewSlotCreate,
) -> InterviewSlotOut:
    """Register a single available interview slot (Responsable / Admin)."""
    slot = _create_slot_record(db, actor, payload, now=datetime.now(timezone.utc))
    db.commit()
    loaded = _load_slot(db, slot.id)
    assert loaded is not None
    return serialize_slot(loaded, viewer=actor)


def create_available_slots_bulk(
    db: Session,
    actor: User,
    payload: InterviewSlotBulkCreate,
) -> List[InterviewSlotOut]:
    """Atomically register multiple available interview slots."""
    now = datetime.now(timezone.utc)
    created_ids: List[int] = []
    for item in payload.slots:
        slot = _create_slot_record(db, actor, item, now=now)
        created_ids.append(slot.id)
    db.commit()
    return [serialize_slot(_load_slot(db, sid), viewer=actor) for sid in created_ids]


def list_interview_slots(
    db: Session,
    viewer: User,
    *,
    institution_id: Optional[int] = None,
    program_id: Optional[int] = None,
    modality: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    available_only: bool = True,
    include_past: bool = False,
) -> List[InterviewSlotOut]:
    """Consult available (or all) interview slots with optional filters."""
    resolved_inst_id = institution_id
    if program_id is not None:
        program = db.get(Program, program_id)
        if program is None:
            raise AppError("Formation introuvable.", status_code=404, code="program_not_found")
        resolved_inst_id = program.institution_id

    stmt = (
        select(InterviewSlot)
        .options(
            selectinload(InterviewSlot.application).selectinload(Application.program),
            selectinload(InterviewSlot.interviewer),
            selectinload(InterviewSlot.institution),
        )
        .order_by(InterviewSlot.scheduled_at.asc(), InterviewSlot.id.asc())
    )
    if viewer.role == "RESPONSABLE":
        stmt = stmt.where(InterviewSlot.institution_id == viewer.institution_id)
    elif resolved_inst_id is not None:
        stmt = stmt.where(InterviewSlot.institution_id == resolved_inst_id)

    if modality:
        stmt = stmt.where(InterviewSlot.modality == modality.strip().upper())
    if available_only:
        stmt = stmt.where(
            InterviewSlot.status == "AVAILABLE",
            InterviewSlot.application_id.is_(None),
        )

    slots = list(db.scalars(stmt).all())
    now = datetime.now(timezone.utc)
    from_utc = _as_utc(date_from) if date_from is not None else None
    to_utc = _as_utc(date_to) if date_to is not None else None

    filtered: List[InterviewSlot] = []
    for slot in slots:
        start_utc = _as_utc(slot.scheduled_at)
        if not include_past and start_utc < now:
            continue
        if from_utc is not None and start_utc < from_utc:
            continue
        if to_utc is not None and start_utc > to_utc:
            continue
        filtered.append(slot)

    return [serialize_slot(slot, viewer=viewer) for slot in filtered]


def _validate_application_for_interview(
    db: Session,
    actor: User,
    application_id: int,
    slot_institution_id: Optional[int],
) -> Application:
    application = db.scalar(
        select(Application)
        .options(selectinload(Application.program))
        .where(Application.id == application_id)
    )
    if application is None:
        raise AppError("Préinscription introuvable.", status_code=404, code="application_not_found")

    if actor.role == "CANDIDAT":
        if application.candidate_id != actor.id:
            raise AppError(
                "Accès refusé à cette préinscription.",
                status_code=403,
                code="application_forbidden",
            )
    elif actor.role == "RESPONSABLE":
        if application.program.institution_id != actor.institution_id:
            raise AppError(
                "Accès refusé. Cette préinscription relève d'une autre institution.",
                status_code=403,
                code="forbidden_institution",
            )

    if application.status not in _ELIGIBLE_APPLICATION_STATUSES:
        raise AppError(
            "Seule une préinscription soumise et active peut recevoir un rendez-vous.",
            status_code=409,
            code="application_not_eligible_for_interview",
        )

    if slot_institution_id is not None and application.program.institution_id != slot_institution_id:
        raise AppError(
            "Ce créneau appartient à une autre institution que la formation choisie.",
            status_code=400,
            code="institution_mismatch",
        )

    existing_active = db.scalar(
        select(InterviewSlot).where(
            InterviewSlot.application_id == application.id,
            InterviewSlot.status.in_(list(_ACTIVE_INTERVIEW_STATUSES)),
        )
    )
    if existing_active is not None:
        raise AppError(
            "Cette préinscription dispose déjà d'un rendez-vous actif.",
            status_code=409,
            code="application_already_has_interview",
        )
    return application


def confirm_interview_slot(
    db: Session,
    slot_id: int,
    actor: User,
    payload: InterviewConfirmRequest,
) -> InterviewSlotOut:
    """Atomically book/confirm an available slot and automatically block concurrent reservations."""
    slot = _load_slot(db, slot_id)
    if slot is None:
        raise AppError("Créneau de rendez-vous introuvable.", status_code=404, code="interview_slot_not_found")

    if actor.role == "RESPONSABLE" and slot.institution_id is not None and slot.institution_id != actor.institution_id:
        raise AppError(
            "Accès refusé. Ce créneau appartient à une autre institution.",
            status_code=403,
            code="forbidden_institution",
        )

    now = datetime.now(timezone.utc)
    if _as_utc(slot.scheduled_at) <= now:
        raise AppError("Ce créneau est déjà passé.", status_code=400, code="slot_in_past")

    if slot.application_id is not None or slot.status != "AVAILABLE":
        raise AppError(
            "Ce créneau est déjà réservé ou n'est plus disponible.",
            status_code=409,
            code="slot_already_reserved",
        )

    application = _validate_application_for_interview(
        db,
        actor,
        payload.application_id,
        slot.institution_id,
    )

    notes = payload.interview_notes if payload.interview_notes is not None else slot.interview_notes
    atomic_stmt = (
        update(InterviewSlot)
        .where(
            InterviewSlot.id == slot.id,
            InterviewSlot.application_id.is_(None),
            InterviewSlot.status == "AVAILABLE",
        )
        .values(
            application_id=application.id,
            status="CONFIRMED",
            booked_at=now,
            interview_notes=notes,
        )
    )
    result = db.execute(atomic_stmt)
    if result.rowcount != 1:
        db.rollback()
        raise AppError(
            "Ce créneau est déjà réservé ou n'est plus disponible.",
            status_code=409,
            code="slot_already_reserved",
        )

    db.commit()
    db.expire_all()
    loaded = _load_slot(db, slot.id)
    assert loaded is not None
    return serialize_slot(loaded, viewer=actor)


def cancel_interview_slot(
    db: Session,
    slot_id: int,
    actor: User,
    *,
    release_slot: bool = True,
) -> InterviewSlotOut:
    """Cancel a booking (releasing future slots back to AVAILABLE) or cancel a slot."""
    slot = _load_slot(db, slot_id)
    if slot is None:
        raise AppError("Créneau de rendez-vous introuvable.", status_code=404, code="interview_slot_not_found")

    if actor.role == "CANDIDAT":
        if slot.application is None or slot.application.candidate_id != actor.id:
            raise AppError("Accès refusé à ce rendez-vous.", status_code=403, code="interview_forbidden")
    elif actor.role == "RESPONSABLE":
        if slot.institution_id is not None and slot.institution_id != actor.institution_id:
            raise AppError(
                "Accès refusé. Ce créneau appartient à une autre institution.",
                status_code=403,
                code="forbidden_institution",
            )

    if slot.status in {"COMPLETED", "CANCELLED"}:
        raise AppError(
            "Ce rendez-vous est déjà terminé ou annulé.",
            status_code=409,
            code="interview_locked",
        )

    now = datetime.now(timezone.utc)
    can_release = release_slot and _as_utc(slot.scheduled_at) > now
    if actor.role == "CANDIDAT":
        if can_release:
            slot.application_id = None
            slot.booked_at = None
            slot.interview_notes = None
            slot.status = "AVAILABLE"
        else:
            slot.status = "CANCELLED"
    else:
        if can_release and slot.application_id is not None:
            slot.application_id = None
            slot.booked_at = None
            slot.status = "AVAILABLE"
        else:
            slot.application_id = None
            slot.booked_at = None
            slot.status = "CANCELLED"

    db.commit()
    db.expire_all()
    loaded = _load_slot(db, slot.id)
    assert loaded is not None
    return serialize_slot(loaded, viewer=actor)


def delete_available_slot(
    db: Session,
    slot_id: int,
    actor: User,
) -> int:
    """Delete an unreserved AVAILABLE (or CANCELLED) slot."""
    slot = _load_slot(db, slot_id)
    if slot is None:
        raise AppError("Créneau introuvable.", status_code=404, code="interview_slot_not_found")
    if actor.role == "RESPONSABLE" and slot.institution_id is not None and slot.institution_id != actor.institution_id:
        raise AppError("Accès refusé à ce créneau.", status_code=403, code="forbidden_institution")
    if slot.application_id is not None or slot.status not in {"AVAILABLE", "CANCELLED"}:
        raise AppError(
            "Impossible de supprimer un créneau déjà réservé ou effectué : annulez-le d'abord.",
            status_code=409,
            code="slot_already_reserved",
        )
    db.delete(slot)
    db.commit()
    return slot_id


def list_my_interviews(db: Session, candidate: User) -> List[InterviewSlotOut]:
    """List appointments linked to the authenticated candidate's applications."""
    stmt = (
        select(InterviewSlot)
        .join(Application, InterviewSlot.application_id == Application.id)
        .options(
            selectinload(InterviewSlot.application).selectinload(Application.program),
            selectinload(InterviewSlot.interviewer),
            selectinload(InterviewSlot.institution),
        )
        .where(Application.candidate_id == candidate.id)
        .order_by(InterviewSlot.scheduled_at.asc(), InterviewSlot.id.asc())
    )
    slots = list(db.scalars(stmt).all())
    return [serialize_slot(slot, viewer=candidate) for slot in slots]


def list_all_interviews_for_review(
    db: Session,
    actor: User,
    *,
    status_filter: Optional[str] = None,
    application_id: Optional[int] = None,
) -> List[InterviewSlotOut]:
    stmt = (
        select(InterviewSlot)
        .options(
            selectinload(InterviewSlot.application).selectinload(Application.program),
            selectinload(InterviewSlot.interviewer),
            selectinload(InterviewSlot.institution),
        )
        .order_by(InterviewSlot.scheduled_at.asc(), InterviewSlot.id.asc())
    )
    if actor.role == "RESPONSABLE":
        stmt = stmt.where(InterviewSlot.institution_id == actor.institution_id)
    if status_filter:
        stmt = stmt.where(InterviewSlot.status == status_filter)
    if application_id is not None:
        stmt = stmt.where(InterviewSlot.application_id == application_id)
    return [serialize_slot(slot, viewer=actor) for slot in db.scalars(stmt).all()]


def schedule_direct_interview(
    db: Session,
    actor: User,
    payload: InterviewDirectScheduleCreate,
) -> InterviewSlotOut:
    """Allow a Responsable/Admin to directly schedule an interview for an application."""
    now = datetime.now(timezone.utc)
    start_utc = _as_utc(payload.scheduled_at)
    if start_utc <= now:
        raise AppError("La date du rendez-vous doit être dans le futur.", status_code=400, code="slot_in_past")

    application = _validate_application_for_interview(db, actor, payload.application_id, None)
    interviewer, institution_id = _resolve_interviewer_and_institution(
        db,
        actor,
        payload.interviewer_id,
        application.program.institution_id,
    )
    _ensure_no_interviewer_overlap(db, interviewer.id, start_utc, payload.duration_minutes)

    slot = InterviewSlot(
        application_id=application.id,
        interviewer_id=interviewer.id,
        institution_id=institution_id,
        scheduled_at=start_utc,
        duration_minutes=payload.duration_minutes,
        modality=payload.modality,
        location_or_link=payload.location_or_link,
        status="SCHEDULED",
        interview_notes=payload.interview_notes,
        booked_at=now,
    )
    db.add(slot)
    db.commit()
    loaded = _load_slot(db, slot.id)
    assert loaded is not None
    return serialize_slot(loaded, viewer=actor)


def update_interview_slot(
    db: Session,
    slot_id: int,
    actor: User,
    payload: InterviewSlotUpdate,
) -> InterviewSlotOut:
    """Update interview timing, modality, status, or notes (Responsable / Admin)."""
    slot = _load_slot(db, slot_id)
    if slot is None:
        raise AppError("Rendez-vous introuvable.", status_code=404, code="interview_slot_not_found")
    if actor.role == "RESPONSABLE" and slot.institution_id is not None and slot.institution_id != actor.institution_id:
        raise AppError("Accès refusé à ce créneau.", status_code=403, code="forbidden_institution")

    fields_set = payload.model_fields_set
    new_interviewer_id = slot.interviewer_id
    if "interviewer_id" in fields_set and payload.interviewer_id is not None:
        interviewer, _ = _resolve_interviewer_and_institution(
            db,
            actor,
            payload.interviewer_id,
            slot.institution_id,
        )
        new_interviewer_id = interviewer.id

    new_start = _as_utc(payload.scheduled_at) if "scheduled_at" in fields_set and payload.scheduled_at else _as_utc(slot.scheduled_at)
    new_duration = payload.duration_minutes if "duration_minutes" in fields_set and payload.duration_minutes is not None else slot.duration_minutes

    if "scheduled_at" in fields_set or "duration_minutes" in fields_set or "interviewer_id" in fields_set:
        _ensure_no_interviewer_overlap(
            db,
            new_interviewer_id,
            new_start,
            new_duration,
            exclude_slot_id=slot.id,
        )
        slot.interviewer_id = new_interviewer_id
        slot.scheduled_at = new_start
        slot.duration_minutes = new_duration

    if "modality" in fields_set and payload.modality is not None:
        slot.modality = payload.modality
    if "location_or_link" in fields_set:
        slot.location_or_link = payload.location_or_link
    if "interview_notes" in fields_set:
        slot.interview_notes = payload.interview_notes
    if "status" in fields_set and payload.status is not None:
        slot.status = payload.status
        if payload.status == "CANCELLED":
            slot.application_id = None
            slot.booked_at = None

    db.commit()
    db.expire_all()
    loaded = _load_slot(db, slot.id)
    assert loaded is not None
    return serialize_slot(loaded, viewer=actor)
