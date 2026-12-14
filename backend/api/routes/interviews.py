"""REST API routes for interview slots and appointment confirmation (SA-75)."""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.interview import (
    InterviewConfirmRequest,
    InterviewDirectScheduleCreate,
    InterviewSlotBulkCreate,
    InterviewSlotCreate,
    InterviewSlotDeleteOut,
    InterviewSlotOut,
    InterviewSlotUpdate,
)
from services.auth_service import require_roles
from services.interview_service import (
    cancel_interview_slot,
    confirm_interview_slot,
    create_available_slot,
    create_available_slots_bulk,
    delete_available_slot,
    list_all_interviews_for_review,
    list_interview_slots,
    list_my_interviews,
    schedule_direct_interview,
    update_interview_slot,
)

router = APIRouter(prefix="/api/interviews", tags=["interviews"])

CANDIDATE_ROLES = ["CANDIDAT"]
MANAGER_ROLES = ["RESPONSABLE", "ADMINISTRATEUR"]
ALL_AUTH_ROLES = ["CANDIDAT", "RESPONSABLE", "ADMINISTRATEUR"]


@router.post("/slots", response_model=InterviewSlotOut, status_code=status.HTTP_201_CREATED)
def register_available_slot(
    payload: InterviewSlotCreate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Register an available interview slot (Responsable / Admin)."""
    return create_available_slot(db, current_user, payload)


@router.post("/slots/bulk", response_model=List[InterviewSlotOut], status_code=status.HTTP_201_CREATED)
def register_available_slots_bulk(
    payload: InterviewSlotBulkCreate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Register multiple available interview slots atomically (Responsable / Admin)."""
    return create_available_slots_bulk(db, current_user, payload)


@router.get("/slots", response_model=List[InterviewSlotOut])
def consult_interview_slots(
    institution_id: Optional[int] = Query(None, ge=1, description="Filtrer par institution"),
    program_id: Optional[int] = Query(None, ge=1, description="Filtrer par formation cible"),
    modality: Optional[str] = Query(None, description="Filtrer : ONLINE ou PRESENTIAL"),
    date_from: Optional[datetime] = Query(None, description="Date minimale ISO"),
    date_to: Optional[datetime] = Query(None, description="Date maximale ISO"),
    available_only: bool = Query(True, description="Uniquement les créneaux disponibles"),
    include_past: bool = Query(False, description="Inclure les créneaux passés"),
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Consult available (or all) interview slots with filtering."""
    return list_interview_slots(
        db,
        current_user,
        institution_id=institution_id,
        program_id=program_id,
        modality=modality,
        date_from=date_from,
        date_to=date_to,
        available_only=available_only,
        include_past=include_past,
    )


@router.post("/slots/{slot_id}/confirm", response_model=InterviewSlotOut)
def confirm_appointment_on_slot(
    slot_id: int,
    payload: InterviewConfirmRequest,
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Confirm an appointment on an available slot and automatically block concurrent bookings."""
    return confirm_interview_slot(db, slot_id, current_user, payload)


@router.post("/slots/{slot_id}/cancel", response_model=InterviewSlotOut)
def cancel_appointment_on_slot(
    slot_id: int,
    release_slot: bool = Query(True, description="Libérer un créneau futur vers AVAILABLE"),
    current_user: User = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    """Cancel an appointment or interview slot."""
    return cancel_interview_slot(db, slot_id, current_user, release_slot=release_slot)


@router.delete("/slots/{slot_id}", response_model=InterviewSlotDeleteOut)
def remove_available_slot(
    slot_id: int,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Delete an unreserved available or cancelled slot (Responsable / Admin)."""
    deleted_id = delete_available_slot(db, slot_id, current_user)
    return InterviewSlotDeleteOut(deleted_slot_id=deleted_id)


@router.get("/me", response_model=List[InterviewSlotOut])
def get_my_interviews(
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """List booked/confirmed interviews for the authenticated candidate."""
    return list_my_interviews(db, current_user)


@router.get("", response_model=List[InterviewSlotOut])
def list_interviews(
    status_filter: Optional[str] = Query(None, alias="status", description="Filtrer par statut"),
    application_id: Optional[int] = Query(None, ge=1, description="Filtrer par candidature"),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """List interview slots and bookings for the reviewer's institution."""
    return list_all_interviews_for_review(
        db,
        current_user,
        status_filter=status_filter,
        application_id=application_id,
    )


@router.post("", response_model=InterviewSlotOut, status_code=status.HTTP_201_CREATED)
def direct_schedule_interview(
    payload: InterviewDirectScheduleCreate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Directly schedule an interview for an eligible application (Responsable / Admin)."""
    return schedule_direct_interview(db, current_user, payload)


@router.patch("/{slot_id}", response_model=InterviewSlotOut)
def patch_interview(
    slot_id: int,
    payload: InterviewSlotUpdate,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    """Update interview timing, modality, status, or evaluation notes."""
    return update_interview_slot(db, slot_id, current_user, payload)
