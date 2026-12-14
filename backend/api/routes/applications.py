"""REST API routes for candidate pre-registration and applications (SA-74)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.application import (
    ApplicationCreate,
    ApplicationDeleteOut,
    ApplicationOut,
    ApplicationStatusUpdate,
    ApplicationUpdate,
)
from services.application_service import (
    cancel_application,
    create_application,
    delete_draft_application,
    get_application_detail,
    list_applications_for_review,
    list_my_applications,
    submit_application,
    update_application,
    update_application_status,
)
from services.auth_service import require_roles

router = APIRouter(prefix="/api/applications", tags=["applications"])

CANDIDATE_ROLES = ["CANDIDAT"]
REVIEWER_ROLES = ["RESPONSABLE", "ADMINISTRATEUR"]
VIEWER_ROLES = ["CANDIDAT", "RESPONSABLE", "ADMINISTRATEUR"]


@router.post("", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def create_pre_registration(
    payload: ApplicationCreate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Save candidate profile + chosen program as a DRAFT or submit directly if submit=true."""
    return create_application(db, current_user, payload)


@router.get("/me", response_model=List[ApplicationOut])
def get_my_applications(
    status_filter: Optional[str] = Query(None, alias="status", description="Filtrer par statut"),
    academic_year: Optional[str] = Query(None, description="Filtrer par année universitaire"),
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """List pre-registration dossiers for the authenticated candidate."""
    return list_my_applications(
        db,
        current_user,
        status_filter=status_filter,
        academic_year=academic_year,
    )


@router.get("", response_model=List[ApplicationOut])
def list_applications(
    status_filter: Optional[str] = Query(None, alias="status", description="Filtrer par statut"),
    program_id: Optional[int] = Query(None, ge=1, description="Filtrer par formation"),
    current_user: User = Depends(require_roles(REVIEWER_ROLES)),
    db: Session = Depends(get_db),
):
    """List submitted pre-registration dossiers scoped to the reviewer's institution."""
    return list_applications_for_review(
        db,
        current_user,
        status_filter=status_filter,
        program_id=program_id,
    )


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(
    application_id: int,
    current_user: User = Depends(require_roles(VIEWER_ROLES)),
    db: Session = Depends(get_db),
):
    """Retrieve a single pre-registration dossier (candidate owner or institution reviewer)."""
    return get_application_detail(db, application_id, current_user)


@router.patch("/{application_id}", response_model=ApplicationOut)
def patch_application_draft(
    application_id: int,
    payload: ApplicationUpdate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Update candidate details, program choice, or motivation while the dossier is a DRAFT."""
    return update_application(db, application_id, current_user, payload)


@router.post("/{application_id}/submit", response_model=ApplicationOut)
def submit_application_draft(
    application_id: int,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Validate all mandatory fields and submit a DRAFT pre-registration."""
    return submit_application(db, application_id, current_user)


@router.post("/{application_id}/cancel", response_model=ApplicationOut)
def cancel_my_application(
    application_id: int,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Cancel a draft or active pending pre-registration."""
    return cancel_application(db, application_id, current_user)


@router.delete("/{application_id}", response_model=ApplicationDeleteOut)
def delete_my_draft_application(
    application_id: int,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Delete a DRAFT pre-registration owned by the candidate."""
    deleted_id = delete_draft_application(db, application_id, current_user)
    return ApplicationDeleteOut(deleted_application_id=deleted_id)


@router.patch("/{application_id}/status", response_model=ApplicationOut)
def change_application_status(
    application_id: int,
    payload: ApplicationStatusUpdate,
    current_user: User = Depends(require_roles(REVIEWER_ROLES)),
    db: Session = Depends(get_db),
):
    """Update application review status and log a reviewer decision (Responsable / Admin)."""
    return update_application_status(db, application_id, current_user, payload)
