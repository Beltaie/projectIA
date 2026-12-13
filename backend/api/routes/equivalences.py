"""REST API routes for candidate equivalence dossiers (SA-70)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.equivalence import (
    EquivalenceComparisonResultOut,
    EquivalenceCourseBulkUpdate,
    EquivalenceCourseCreate,
    EquivalenceCourseDeleteOut,
    EquivalenceCourseOut,
    EquivalenceCourseUpdate,
    EquivalenceDecisionRequest,
    EquivalenceDocumentDeleteOut,
    EquivalenceDocumentUploadResponse,
    EquivalenceDossierCreate,
    EquivalenceDossierDetailOut,
    EquivalenceDossierSummaryOut,
    EquivalenceDossierUpdate,
    EquivalenceReportOut,
)
from services.auth_service import require_roles
from services.equivalence_service import (
    add_course,
    bulk_upsert_courses,
    compare_dossier_with_program,
    create_dossier,
    decide_equivalence_dossier,
    delete_course,
    delete_dossier_document,
    generate_equivalence_report,
    get_dossier_detail,
    get_equivalence_report,
    get_review_dossier_detail,
    list_candidate_dossiers,
    list_review_dossiers,
    submit_dossier,
    update_course,
    update_dossier,
    upload_dossier_document,
)

router = APIRouter(prefix="/api/equivalences", tags=["equivalences"])

CANDIDATE_ROLES = ["CANDIDAT"]
REVIEWER_ROLES = ["RESPONSABLE", "ADMINISTRATEUR"]
REPORT_ACTOR_ROLES = ["CANDIDAT", "RESPONSABLE", "ADMINISTRATEUR"]


@router.post("/dossiers", response_model=EquivalenceDossierDetailOut, status_code=status.HTTP_201_CREATED)
def create_equivalence_dossier(
    payload: EquivalenceDossierCreate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Create a draft equivalence dossier for the authenticated candidate."""
    return create_dossier(db, current_user, payload)


@router.get("/dossiers", response_model=List[EquivalenceDossierSummaryOut])
def list_my_equivalence_dossiers(
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """List equivalence dossiers belonging to the authenticated candidate."""
    return list_candidate_dossiers(db, current_user)


@router.get("/dossiers/{dossier_id}", response_model=EquivalenceDossierDetailOut)
def get_my_equivalence_dossier(
    dossier_id: int,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Retrieve full details (uploaded proofs + extracted/corrected courses) of a candidate dossier."""
    return get_dossier_detail(db, dossier_id, current_user)


@router.patch("/dossiers/{dossier_id}", response_model=EquivalenceDossierDetailOut)
def update_my_equivalence_dossier(
    dossier_id: int,
    payload: EquivalenceDossierUpdate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Update dossier metadata while it remains editable."""
    return update_dossier(db, dossier_id, current_user, payload)


@router.post(
    "/dossiers/{dossier_id}/documents",
    response_model=EquivalenceDocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_equivalence_document(
    dossier_id: int,
    file: UploadFile = File(...),
    document_kind: str = Form(..., description="TRANSCRIPT ou COURSE_DESCRIPTION"),
    replace_previous_courses: bool = Form(False),
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Upload a transcript or course description, extract useful info, and persist it."""
    doc, courses, metadata_updated = await upload_dossier_document(
        db,
        dossier_id,
        current_user,
        file,
        document_kind,
        replace_previous_courses=replace_previous_courses,
    )
    return EquivalenceDocumentUploadResponse(
        document=doc,
        extracted_courses=courses,
        dossier_metadata_updated=metadata_updated,
    )


@router.delete(
    "/dossiers/{dossier_id}/documents/{document_id}",
    response_model=EquivalenceDocumentDeleteOut,
)
def remove_equivalence_document(
    dossier_id: int,
    document_id: int,
    delete_extracted_courses: bool = Query(True),
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Delete an uploaded proof from the candidate dossier."""
    deleted_doc_id, deleted_courses = delete_dossier_document(
        db,
        dossier_id,
        document_id,
        current_user,
        delete_extracted_courses=delete_extracted_courses,
    )
    return EquivalenceDocumentDeleteOut(
        deleted_document_id=deleted_doc_id,
        deleted_courses_count=deleted_courses,
    )


@router.post(
    "/dossiers/{dossier_id}/courses",
    response_model=EquivalenceCourseOut,
    status_code=status.HTTP_201_CREATED,
)
def add_equivalence_course(
    dossier_id: int,
    payload: EquivalenceCourseCreate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Manually add a missing course or module to the dossier."""
    return add_course(db, dossier_id, current_user, payload)


@router.patch(
    "/dossiers/{dossier_id}/courses/{course_id}",
    response_model=EquivalenceCourseOut,
)
def update_equivalence_course(
    dossier_id: int,
    course_id: int,
    payload: EquivalenceCourseUpdate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Correct or confirm extracted data for a single course."""
    return update_course(db, dossier_id, course_id, current_user, payload)


@router.put(
    "/dossiers/{dossier_id}/courses",
    response_model=List[EquivalenceCourseOut],
)
def bulk_update_equivalence_courses(
    dossier_id: int,
    payload: EquivalenceCourseBulkUpdate,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Bulk update/add corrected courses for a dossier."""
    return bulk_upsert_courses(db, dossier_id, current_user, payload)


@router.delete(
    "/dossiers/{dossier_id}/courses/{course_id}",
    response_model=EquivalenceCourseDeleteOut,
)
def remove_equivalence_course(
    dossier_id: int,
    course_id: int,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Remove an erroneous or unwanted course entry from the dossier."""
    deleted_id = delete_course(db, dossier_id, course_id, current_user)
    return EquivalenceCourseDeleteOut(deleted_course_id=deleted_id)


@router.post(
    "/dossiers/{dossier_id}/submit",
    response_model=EquivalenceDossierDetailOut,
)
def submit_equivalence_dossier(
    dossier_id: int,
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Finalize candidate corrections and mark the dossier as submitted."""
    return submit_dossier(db, dossier_id, current_user)


@router.post(
    "/dossiers/{dossier_id}/compare",
    response_model=EquivalenceComparisonResultOut,
)
def compare_equivalence_dossier(
    dossier_id: int,
    program_id: Optional[int] = Query(
        None,
        ge=1,
        description="Programme ingénieur optionnel à comparer (par défaut : target_program_id du dossier)",
    ),
    current_user: User = Depends(require_roles(CANDIDATE_ROLES)),
    db: Session = Depends(get_db),
):
    """Compare candidate courses with an official engineering curriculum (SA-71)."""
    return compare_dossier_with_program(
        db,
        dossier_id,
        current_user,
        target_program_id=program_id,
    )


@router.post(
    "/dossiers/{dossier_id}/report",
    response_model=EquivalenceReportOut,
)
def generate_dossier_report(
    dossier_id: int,
    program_id: Optional[int] = Query(
        None,
        ge=1,
        description="Programme ingénieur optionnel à utiliser pour figer le rapport",
    ),
    current_user: User = Depends(require_roles(REPORT_ACTOR_ROLES)),
    db: Session = Depends(get_db),
):
    """Persist comparison results in a report and set dossier state to TO_REVIEW (SA-72)."""
    return generate_equivalence_report(
        db,
        dossier_id,
        current_user,
        target_program_id=program_id,
    )


@router.get(
    "/dossiers/{dossier_id}/report",
    response_model=EquivalenceReportOut,
)
def read_dossier_report(
    dossier_id: int,
    current_user: User = Depends(require_roles(REPORT_ACTOR_ROLES)),
    db: Session = Depends(get_db),
):
    """Retrieve the persisted equivalence report associated with a dossier (SA-72)."""
    return get_equivalence_report(db, dossier_id, current_user)


@router.post(
    "/dossiers/{dossier_id}/decision",
    response_model=EquivalenceReportOut,
)
def decide_dossier_equivalence(
    dossier_id: int,
    payload: EquivalenceDecisionRequest,
    current_user: User = Depends(require_roles(REVIEWER_ROLES)),
    db: Session = Depends(get_db),
):
    """Record the final human decision (APPROVED / REJECTED) by a Responsable or Admin (SA-72)."""
    return decide_equivalence_dossier(db, dossier_id, current_user, payload)


@router.get(
    "/review/dossiers",
    response_model=List[EquivalenceDossierSummaryOut],
)
def list_dossiers_for_review(
    status: Optional[str] = Query(None, description="Filtrer : SUBMITTED, TO_REVIEW, APPROVED, REJECTED"),
    current_user: User = Depends(require_roles(REVIEWER_ROLES)),
    db: Session = Depends(get_db),
):
    """List submitted/reviewable equivalence dossiers scoped to the reviewer's institution (SA-72)."""
    return list_review_dossiers(db, current_user, status_filter=status)


@router.get(
    "/review/dossiers/{dossier_id}",
    response_model=EquivalenceDossierDetailOut,
)
def inspect_dossier_for_review(
    dossier_id: int,
    current_user: User = Depends(require_roles(REVIEWER_ROLES)),
    db: Session = Depends(get_db),
):
    """Inspect full candidate dossier details for academic review (SA-72)."""
    return get_review_dossier_detail(db, dossier_id, current_user)
