"""Business service for candidate equivalence dossiers (SA-70)."""

from datetime import datetime, timezone
from typing import List, Optional, Tuple
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from models.catalog import Program, ProgramCourse
from models.equivalence import (
    EQUIVALENCE_DOCUMENT_KINDS,
    EQUIVALENCE_STATUS_LABELS,
    EquivalenceCourse,
    EquivalenceDocument,
    EquivalenceDossier,
    EquivalenceReport,
)
from models.user import User
from schemas.equivalence import (
    EquivalenceComparisonResultOut,
    EquivalenceCourseBulkUpdate,
    EquivalenceCourseCreate,
    EquivalenceCourseOut,
    EquivalenceCourseUpdate,
    EquivalenceDecisionRequest,
    EquivalenceDocumentOut,
    EquivalenceDossierCreate,
    EquivalenceDossierDetailOut,
    EquivalenceDossierSummaryOut,
    EquivalenceDossierUpdate,
    EquivalenceReportOut,
)
from services.document_extraction import ExtractionError, extract_document
from services.equivalence_comparison import compare_dossier_to_curriculum
from services.equivalence_extraction import extract_equivalence_data
from services.file_storage import delete_stored_file, save_upload_file

_UNEDITABLE_STATUS_MSG = "Ce dossier d'équivalence n'est plus modifiable."


def _load_dossier_with_relations(db: Session, dossier_id: int) -> Optional[EquivalenceDossier]:
    stmt = (
        select(EquivalenceDossier)
        .options(
            selectinload(EquivalenceDossier.target_program),
            selectinload(EquivalenceDossier.documents),
            selectinload(EquivalenceDossier.courses),
            selectinload(EquivalenceDossier.report).selectinload(EquivalenceReport.reviewer),
            selectinload(EquivalenceDossier.report).selectinload(EquivalenceReport.target_program),
        )
        .where(EquivalenceDossier.id == dossier_id)
    )
    return db.scalar(stmt)


def get_owned_dossier(
    db: Session,
    dossier_id: int,
    candidate: User,
    *,
    require_editable: bool = False,
) -> EquivalenceDossier:
    dossier = _load_dossier_with_relations(db, dossier_id)
    if dossier is None:
        raise AppError(
            "Dossier d'équivalence introuvable.",
            status_code=404,
            code="equivalence_dossier_not_found",
        )
    if dossier.candidate_id != candidate.id:
        raise AppError(
            "Accès refusé à ce dossier d'équivalence.",
            status_code=403,
            code="equivalence_dossier_forbidden",
        )
    if require_editable and dossier.status != "DRAFT":
        raise AppError(
            _UNEDITABLE_STATUS_MSG,
            status_code=409,
            code="equivalence_dossier_locked",
        )
    return dossier


def _ensure_active_program(db: Session, program_id: int) -> Program:
    program = db.get(Program, program_id)
    if program is None:
        raise AppError("Programme introuvable.", status_code=404, code="program_not_found")
    if not program.is_active:
        raise AppError("Ce programme n'est pas actif.", status_code=400, code="inactive_program")
    return program


def serialize_dossier_summary(dossier: EquivalenceDossier) -> EquivalenceDossierSummaryOut:
    verified_count = sum(1 for course in dossier.courses if course.is_verified_by_candidate)
    return EquivalenceDossierSummaryOut(
        id=dossier.id,
        dossier_number=dossier.dossier_number,
        candidate_id=dossier.candidate_id,
        target_program_id=dossier.target_program_id,
        target_program_code=dossier.target_program.code if dossier.target_program else None,
        target_program_name=dossier.target_program.name_fr if dossier.target_program else None,
        academic_year=dossier.academic_year,
        previous_institution=dossier.previous_institution,
        previous_diploma=dossier.previous_diploma,
        candidate_comment=dossier.candidate_comment,
        status=dossier.status,
        submitted_at=dossier.submitted_at,
        documents_count=len(dossier.documents),
        courses_count=len(dossier.courses),
        verified_courses_count=verified_count,
        created_at=dossier.created_at,
        updated_at=dossier.updated_at,
    )


def serialize_dossier_detail(dossier: EquivalenceDossier) -> EquivalenceDossierDetailOut:
    return EquivalenceDossierDetailOut(
        id=dossier.id,
        dossier_number=dossier.dossier_number,
        candidate_id=dossier.candidate_id,
        target_program_id=dossier.target_program_id,
        target_program_code=dossier.target_program.code if dossier.target_program else None,
        target_program_name=dossier.target_program.name_fr if dossier.target_program else None,
        academic_year=dossier.academic_year,
        previous_institution=dossier.previous_institution,
        previous_diploma=dossier.previous_diploma,
        candidate_comment=dossier.candidate_comment,
        status=dossier.status,
        submitted_at=dossier.submitted_at,
        documents=[EquivalenceDocumentOut.model_validate(doc) for doc in dossier.documents],
        courses=[EquivalenceCourseOut.model_validate(course) for course in dossier.courses],
        created_at=dossier.created_at,
        updated_at=dossier.updated_at,
    )


def create_dossier(
    db: Session,
    candidate: User,
    payload: EquivalenceDossierCreate,
) -> EquivalenceDossierDetailOut:
    _ensure_active_program(db, payload.target_program_id)
    dossier_number = f"EQ-{datetime.now(timezone.utc).year}-{uuid4().hex[:8].upper()}"
    dossier = EquivalenceDossier(
        dossier_number=dossier_number,
        candidate_id=candidate.id,
        target_program_id=payload.target_program_id,
        academic_year=payload.academic_year,
        previous_institution=payload.previous_institution,
        previous_diploma=payload.previous_diploma,
        candidate_comment=payload.candidate_comment,
        status="DRAFT",
    )
    db.add(dossier)
    db.commit()
    loaded = get_owned_dossier(db, dossier.id, candidate)
    return serialize_dossier_detail(loaded)


def list_candidate_dossiers(db: Session, candidate: User) -> List[EquivalenceDossierSummaryOut]:
    stmt = (
        select(EquivalenceDossier)
        .options(
            selectinload(EquivalenceDossier.target_program),
            selectinload(EquivalenceDossier.documents),
            selectinload(EquivalenceDossier.courses),
        )
        .where(EquivalenceDossier.candidate_id == candidate.id)
        .order_by(EquivalenceDossier.created_at.desc(), EquivalenceDossier.id.desc())
    )
    dossiers = list(db.scalars(stmt).all())
    return [serialize_dossier_summary(dossier) for dossier in dossiers]


def get_dossier_detail(
    db: Session,
    dossier_id: int,
    candidate: User,
) -> EquivalenceDossierDetailOut:
    dossier = get_owned_dossier(db, dossier_id, candidate)
    return serialize_dossier_detail(dossier)


def update_dossier(
    db: Session,
    dossier_id: int,
    candidate: User,
    payload: EquivalenceDossierUpdate,
) -> EquivalenceDossierDetailOut:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    fields_set = payload.model_fields_set

    if "target_program_id" in fields_set:
        if payload.target_program_id is None:
            raise AppError("Le programme cible ne peut pas être vide.", status_code=400, code="invalid_program")
        _ensure_active_program(db, payload.target_program_id)
        dossier.target_program_id = payload.target_program_id
    if "academic_year" in fields_set:
        if payload.academic_year is None:
            raise AppError(
                "L'année universitaire ne peut pas être vide.",
                status_code=400,
                code="invalid_academic_year",
            )
        dossier.academic_year = payload.academic_year
    if "previous_institution" in fields_set:
        dossier.previous_institution = payload.previous_institution
    if "previous_diploma" in fields_set:
        dossier.previous_diploma = payload.previous_diploma
    if "candidate_comment" in fields_set:
        dossier.candidate_comment = payload.candidate_comment

    db.commit()
    reloaded = get_owned_dossier(db, dossier.id, candidate)
    return serialize_dossier_detail(reloaded)


async def upload_dossier_document(
    db: Session,
    dossier_id: int,
    candidate: User,
    file: UploadFile,
    document_kind: str,
    *,
    replace_previous_courses: bool = False,
) -> Tuple[EquivalenceDocumentOut, List[EquivalenceCourseOut], bool]:
    if document_kind not in EQUIVALENCE_DOCUMENT_KINDS:
        raise AppError(
            "Type de pièce invalide (TRANSCRIPT ou COURSE_DESCRIPTION uniquement).",
            status_code=400,
            code="invalid_document_kind",
        )

    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    stored = await save_upload_file(
        file,
        subdir=f"equivalences/dossier-{dossier.id}",
        verify_signature=True,
    )

    extraction_status = "complete"
    extraction_warnings: List[str] = []
    extracted_text = ""
    extracted_metadata: dict = {}
    parsed_courses = []

    try:
        extraction = extract_document(stored.storage_path)
        bundle = extract_equivalence_data(extraction, document_kind)
        extraction_status = extraction.status
        extraction_warnings = list(extraction.warnings)
        extracted_text = extraction.full_text
        extracted_metadata = dict(bundle.metadata)
        parsed_courses = list(bundle.courses)
    except ExtractionError as exc:
        if exc.code in {"unreadable_scanned_pdf", "unreadable_scanned_docx"}:
            # Keep scanned proof attached so the candidate is warned and can add/correct courses manually.
            extraction_status = "failed"
            extraction_warnings = [str(exc)]
            extracted_metadata = {"error_code": exc.code}
        else:
            delete_stored_file(stored.relative_path)
            raise AppError(str(exc), status_code=422, code=exc.code) from exc
    except Exception:
        delete_stored_file(stored.relative_path)
        raise

    dossier_metadata_updated = False
    try:
        if replace_previous_courses and parsed_courses:
            for old_course in list(dossier.courses):
                if not old_course.is_verified_by_candidate:
                    db.delete(old_course)
            db.flush()

        doc = EquivalenceDocument(
            dossier_id=dossier.id,
            document_kind=document_kind,
            original_filename=stored.original_filename,
            file_path=stored.relative_path,
            file_type=stored.extension.lstrip("."),
            size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            extraction_status=extraction_status,
            extraction_warnings=extraction_warnings,
            extracted_text=extracted_text,
            extracted_metadata=extracted_metadata,
        )
        db.add(doc)
        db.flush()

        created_courses: List[EquivalenceCourse] = []
        for item in parsed_courses:
            course = EquivalenceCourse(
                dossier_id=dossier.id,
                source_document_id=doc.id,
                code=item.code,
                title=item.title,
                semester=item.semester,
                academic_year=item.academic_year,
                credits=item.credits,
                hours_total=item.hours_total,
                hours_lecture=item.hours_lecture,
                hours_td_tp=item.hours_td_tp,
                grade=item.grade,
                grade_scale=item.grade_scale,
                grade_raw=item.grade_raw,
                description=item.description,
                competencies=list(item.competencies),
                is_verified_by_candidate=False,
                extraction_confidence=item.extraction_confidence,
            )
            db.add(course)
            created_courses.append(course)

        if not dossier.previous_institution and extracted_metadata.get("detected_institution"):
            dossier.previous_institution = extracted_metadata["detected_institution"]
            dossier_metadata_updated = True
        if not dossier.previous_diploma and extracted_metadata.get("detected_diploma"):
            dossier.previous_diploma = extracted_metadata["detected_diploma"]
            dossier_metadata_updated = True

        db.commit()
        db.refresh(doc)
        for course in created_courses:
            db.refresh(course)
    except Exception:
        db.rollback()
        delete_stored_file(stored.relative_path)
        raise

    return (
        EquivalenceDocumentOut.model_validate(doc),
        [EquivalenceCourseOut.model_validate(course) for course in created_courses],
        dossier_metadata_updated,
    )


def delete_dossier_document(
    db: Session,
    dossier_id: int,
    document_id: int,
    candidate: User,
    *,
    delete_extracted_courses: bool = True,
) -> Tuple[int, int]:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    doc = db.scalar(
        select(EquivalenceDocument).where(
            EquivalenceDocument.id == document_id,
            EquivalenceDocument.dossier_id == dossier.id,
        )
    )
    if doc is None:
        raise AppError(
            "Document d'équivalence introuvable.",
            status_code=404,
            code="equivalence_document_not_found",
        )

    linked_courses = [course for course in dossier.courses if course.source_document_id == doc.id]
    deleted_courses_count = 0
    for course in linked_courses:
        if delete_extracted_courses:
            db.delete(course)
            deleted_courses_count += 1
        else:
            course.source_document_id = None
    db.flush()
    db.expire(doc, ["courses"])

    stored_rel_path = doc.file_path
    db.delete(doc)
    db.commit()
    delete_stored_file(stored_rel_path)
    return document_id, deleted_courses_count


def add_course(
    db: Session,
    dossier_id: int,
    candidate: User,
    payload: EquivalenceCourseCreate,
) -> EquivalenceCourseOut:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    course = EquivalenceCourse(
        dossier_id=dossier.id,
        source_document_id=None,
        code=payload.code,
        title=payload.title,
        semester=payload.semester,
        academic_year=payload.academic_year,
        credits=payload.credits,
        hours_total=payload.hours_total,
        hours_lecture=payload.hours_lecture,
        hours_td_tp=payload.hours_td_tp,
        grade=payload.grade,
        grade_scale=payload.grade_scale,
        grade_raw=payload.grade_raw,
        description=payload.description,
        competencies=payload.competencies,
        is_verified_by_candidate=payload.is_verified_by_candidate,
        extraction_confidence=None,
    )
    db.add(course)
    db.commit()
    db.refresh(course)
    return EquivalenceCourseOut.model_validate(course)


def _apply_course_patch(course: EquivalenceCourse, payload: EquivalenceCourseUpdate) -> None:
    fields_set = payload.model_fields_set
    if "title" in fields_set:
        if not payload.title:
            raise AppError("L'intitulé de la matière ne peut pas être vide.", status_code=400, code="invalid_course_title")
        course.title = payload.title
    for field_name in (
        "code",
        "semester",
        "academic_year",
        "credits",
        "hours_total",
        "hours_lecture",
        "hours_td_tp",
        "grade",
        "grade_scale",
        "grade_raw",
        "description",
    ):
        if field_name in fields_set:
            setattr(course, field_name, getattr(payload, field_name))
    if "competencies" in fields_set:
        course.competencies = payload.competencies or []

    if "is_verified_by_candidate" in fields_set and payload.is_verified_by_candidate is not None:
        course.is_verified_by_candidate = payload.is_verified_by_candidate
    else:
        course.is_verified_by_candidate = True


def update_course(
    db: Session,
    dossier_id: int,
    course_id: int,
    candidate: User,
    payload: EquivalenceCourseUpdate,
) -> EquivalenceCourseOut:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    course = db.scalar(
        select(EquivalenceCourse).where(
            EquivalenceCourse.id == course_id,
            EquivalenceCourse.dossier_id == dossier.id,
        )
    )
    if course is None:
        raise AppError("Matière introuvable dans ce dossier.", status_code=404, code="equivalence_course_not_found")

    _apply_course_patch(course, payload)
    db.commit()
    db.refresh(course)
    return EquivalenceCourseOut.model_validate(course)


def bulk_upsert_courses(
    db: Session,
    dossier_id: int,
    candidate: User,
    payload: EquivalenceCourseBulkUpdate,
) -> List[EquivalenceCourseOut]:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    existing_by_id = {course.id: course for course in dossier.courses}
    kept_ids = set()

    for item in payload.courses:
        if item.id is not None:
            existing = existing_by_id.get(item.id)
            if existing is None:
                raise AppError(
                    f"Matière {item.id} introuvable dans ce dossier.",
                    status_code=404,
                    code="equivalence_course_not_found",
                )
            _apply_course_patch(existing, item)
            kept_ids.add(existing.id)
        else:
            if not item.title:
                raise AppError(
                    "L'intitulé de chaque nouvelle matière est obligatoire.",
                    status_code=400,
                    code="invalid_course_title",
                )
            created = EquivalenceCourse(
                dossier_id=dossier.id,
                source_document_id=None,
                code=item.code,
                title=item.title,
                semester=item.semester,
                academic_year=item.academic_year,
                credits=item.credits,
                hours_total=item.hours_total,
                hours_lecture=item.hours_lecture,
                hours_td_tp=item.hours_td_tp,
                grade=item.grade,
                grade_scale=item.grade_scale,
                grade_raw=item.grade_raw,
                description=item.description,
                competencies=item.competencies or [],
                is_verified_by_candidate=(
                    item.is_verified_by_candidate if item.is_verified_by_candidate is not None else True
                ),
            )
            db.add(created)
            db.flush()
            kept_ids.add(created.id)

    if payload.replace_all:
        for existing_id, existing in existing_by_id.items():
            if existing_id not in kept_ids:
                db.delete(existing)

    db.commit()
    refreshed = list(
        db.scalars(
            select(EquivalenceCourse)
            .where(EquivalenceCourse.dossier_id == dossier.id)
            .order_by(EquivalenceCourse.id)
        ).all()
    )
    return [EquivalenceCourseOut.model_validate(course) for course in refreshed]


def delete_course(
    db: Session,
    dossier_id: int,
    course_id: int,
    candidate: User,
) -> int:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    course = db.scalar(
        select(EquivalenceCourse).where(
            EquivalenceCourse.id == course_id,
            EquivalenceCourse.dossier_id == dossier.id,
        )
    )
    if course is None:
        raise AppError("Matière introuvable dans ce dossier.", status_code=404, code="equivalence_course_not_found")
    db.delete(course)
    db.commit()
    return course_id


def submit_dossier(
    db: Session,
    dossier_id: int,
    candidate: User,
) -> EquivalenceDossierDetailOut:
    dossier = get_owned_dossier(db, dossier_id, candidate, require_editable=True)
    if not dossier.documents:
        raise AppError(
            "Veuillez déposer au moins un relevé ou descriptif avant de soumettre le dossier.",
            status_code=400,
            code="missing_equivalence_documents",
        )
    if not dossier.courses:
        raise AppError(
            "Veuillez vérifier ou saisir au moins une matière avant de soumettre le dossier.",
            status_code=400,
            code="missing_equivalence_courses",
        )
    dossier.status = "SUBMITTED"
    dossier.submitted_at = datetime.now(timezone.utc)
    db.commit()
    reloaded = get_owned_dossier(db, dossier.id, candidate)
    return serialize_dossier_detail(reloaded)


def _compute_dossier_comparison(
    db: Session,
    dossier: EquivalenceDossier,
    *,
    target_program_id: Optional[int] = None,
) -> tuple[Program, EquivalenceComparisonResultOut]:
    if not dossier.courses:
        raise AppError(
            "Le dossier ne contient aucune matière à comparer.",
            status_code=400,
            code="missing_equivalence_courses",
        )

    program_id = target_program_id if target_program_id is not None else dossier.target_program_id
    program = _ensure_active_program(db, program_id)
    if program.track != "INGENIEUR":
        raise AppError(
            "La comparaison d'équivalence s'applique uniquement aux programmes du cycle ingénieur.",
            status_code=400,
            code="invalid_target_track",
        )

    official_courses = list(
        db.scalars(
            select(ProgramCourse)
            .where(ProgramCourse.program_id == program.id)
            .order_by(ProgramCourse.id)
        ).all()
    )
    if not official_courses:
        raise AppError(
            "Aucune matière officielle n'est encore configurée pour ce programme ingénieur.",
            status_code=400,
            code="missing_program_curriculum",
        )

    comparison = compare_dossier_to_curriculum(
        dossier=dossier,
        target_program=program,
        official_courses=official_courses,
        candidate_courses=dossier.courses,
    )
    return program, comparison


def compare_dossier_with_program(
    db: Session,
    dossier_id: int,
    candidate: User,
    *,
    target_program_id: Optional[int] = None,
) -> EquivalenceComparisonResultOut:
    """Compare a candidate equivalence dossier against an official engineering curriculum (SA-71)."""
    dossier = get_owned_dossier(db, dossier_id, candidate)
    _, comparison = _compute_dossier_comparison(
        db,
        dossier,
        target_program_id=target_program_id,
    )
    return comparison


def _ensure_authorized_dossier_actor(
    db: Session,
    dossier_id: int,
    actor: User,
) -> EquivalenceDossier:
    dossier = _load_dossier_with_relations(db, dossier_id)
    if dossier is None:
        raise AppError(
            "Dossier d'équivalence introuvable.",
            status_code=404,
            code="equivalence_dossier_not_found",
        )
    if actor.role == "CANDIDAT":
        if dossier.candidate_id != actor.id:
            raise AppError(
                "Accès refusé à ce dossier d'équivalence.",
                status_code=403,
                code="equivalence_dossier_forbidden",
            )
        return dossier

    if actor.role == "RESPONSABLE":
        if dossier.target_program and actor.institution_id != dossier.target_program.institution_id:
            raise AppError(
                "Accès refusé. Vous ne pouvez instruire que les dossiers de votre institution.",
                status_code=403,
                code="forbidden_institution",
            )
    elif actor.role != "ADMINISTRATEUR":
        raise AppError("Rôle non autorisé.", status_code=403, code="forbidden")

    if dossier.status == "DRAFT":
        raise AppError(
            "Ce dossier est encore en brouillon et n'a pas encore été soumis par le candidat.",
            status_code=409,
            code="equivalence_dossier_not_submitted",
        )
    return dossier


def serialize_report(
    report: EquivalenceReport,
    dossier: Optional[EquivalenceDossier] = None,
) -> EquivalenceReportOut:
    target_dossier = dossier or report.dossier
    target_program = report.target_program or (target_dossier.target_program if target_dossier else None)
    reviewer_name = (
        f"{report.reviewer.first_name} {report.reviewer.last_name}".strip()
        if report.reviewer is not None
        else None
    )
    return EquivalenceReportOut(
        id=report.id,
        dossier_id=report.dossier_id,
        dossier_number=target_dossier.dossier_number if target_dossier else None,
        target_program_id=report.target_program_id,
        target_program_code=target_program.code if target_program else None,
        target_program_name=target_program.name_fr if target_program else None,
        generated_by_id=report.generated_by_id,
        status=report.status,
        status_label=EQUIVALENCE_STATUS_LABELS.get(report.status, report.status),
        indicative_equivalence_rate=float(report.indicative_equivalence_rate),
        total_official_courses=report.total_official_courses,
        matched_courses_count=report.matched_courses_count,
        partial_courses_count=report.partial_courses_count,
        missing_courses_count=report.missing_courses_count,
        comparison_snapshot=dict(report.comparison_snapshot or {}),
        missing_courses_snapshot=list(report.missing_courses_snapshot or []),
        warnings=list(report.warnings or []),
        reviewer_id=report.reviewer_id,
        reviewer_name=reviewer_name,
        decision_comment=report.decision_comment,
        decided_at=report.decided_at,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def _upsert_report_record(
    db: Session,
    dossier: EquivalenceDossier,
    actor: User,
    *,
    target_program_id: Optional[int] = None,
) -> EquivalenceReport:
    program, comparison = _compute_dossier_comparison(
        db,
        dossier,
        target_program_id=target_program_id,
    )
    snapshot = comparison.model_dump(mode="json")
    missing_snapshot = [item.model_dump(mode="json") for item in comparison.missing_courses]

    report = dossier.report
    if report is None:
        report = EquivalenceReport(
            dossier_id=dossier.id,
            target_program_id=program.id,
            generated_by_id=actor.id,
            status="TO_REVIEW",
            indicative_equivalence_rate=comparison.indicative_equivalence_rate,
            total_official_courses=comparison.total_official_courses,
            matched_courses_count=comparison.matched_courses_count,
            partial_courses_count=comparison.partial_courses_count,
            missing_courses_count=comparison.missing_courses_count,
            comparison_snapshot=snapshot,
            missing_courses_snapshot=missing_snapshot,
            warnings=list(comparison.warnings),
        )
        db.add(report)
    else:
        report.target_program_id = program.id
        report.generated_by_id = actor.id
        report.status = "TO_REVIEW"
        report.indicative_equivalence_rate = comparison.indicative_equivalence_rate
        report.total_official_courses = comparison.total_official_courses
        report.matched_courses_count = comparison.matched_courses_count
        report.partial_courses_count = comparison.partial_courses_count
        report.missing_courses_count = comparison.missing_courses_count
        report.comparison_snapshot = snapshot
        report.missing_courses_snapshot = missing_snapshot
        report.warnings = list(comparison.warnings)
        report.reviewer_id = None
        report.decision_comment = None
        report.decided_at = None

    dossier.status = "TO_REVIEW"
    if dossier.submitted_at is None:
        dossier.submitted_at = datetime.now(timezone.utc)
    return report


def generate_equivalence_report(
    db: Session,
    dossier_id: int,
    actor: User,
    *,
    target_program_id: Optional[int] = None,
) -> EquivalenceReportOut:
    """Persist SA-71 comparison results in an equivalence report ready for human review (SA-72)."""
    dossier = _ensure_authorized_dossier_actor(db, dossier_id, actor)
    if dossier.status in {"APPROVED", "REJECTED"}:
        raise AppError(
            "La décision finale a déjà été prise sur ce dossier : le rapport est figé.",
            status_code=409,
            code="equivalence_decision_already_finalized",
        )
    if actor.role == "CANDIDAT" and not dossier.documents:
        raise AppError(
            "Veuillez déposer au moins un relevé ou descriptif avant de générer le rapport.",
            status_code=400,
            code="missing_equivalence_documents",
        )

    report = _upsert_report_record(
        db,
        dossier,
        actor,
        target_program_id=target_program_id,
    )
    db.commit()
    reloaded = _load_dossier_with_relations(db, dossier.id)
    assert reloaded is not None and reloaded.report is not None
    return serialize_report(reloaded.report, reloaded)


def get_equivalence_report(
    db: Session,
    dossier_id: int,
    actor: User,
) -> EquivalenceReportOut:
    """Retrieve the persisted equivalence report associated with a dossier (SA-72)."""
    dossier = _ensure_authorized_dossier_actor(db, dossier_id, actor)
    if dossier.report is None:
        raise AppError(
            "Aucun rapport d'équivalence n'a encore été généré pour ce dossier.",
            status_code=404,
            code="equivalence_report_not_found",
        )
    return serialize_report(dossier.report, dossier)


def list_review_dossiers(
    db: Session,
    reviewer: User,
    *,
    status_filter: Optional[str] = None,
) -> List[EquivalenceDossierSummaryOut]:
    """List submitted/reviewable equivalence dossiers for a Responsable (institution-scoped) or Admin."""
    if reviewer.role not in {"RESPONSABLE", "ADMINISTRATEUR"}:
        raise AppError("Accès réservé aux responsables et administrateurs.", status_code=403, code="forbidden")

    allowed_review_statuses = {"SUBMITTED", "TO_REVIEW", "APPROVED", "REJECTED"}
    if status_filter is not None and status_filter not in allowed_review_statuses:
        raise AppError(
            f"Statut de filtrage invalide. Valeurs autorisées : {', '.join(sorted(allowed_review_statuses))}",
            status_code=400,
            code="invalid_status_filter",
        )

    stmt = (
        select(EquivalenceDossier)
        .join(Program, EquivalenceDossier.target_program_id == Program.id)
        .options(
            selectinload(EquivalenceDossier.target_program),
            selectinload(EquivalenceDossier.documents),
            selectinload(EquivalenceDossier.courses),
        )
        .where(EquivalenceDossier.status != "DRAFT")
    )
    if reviewer.role == "RESPONSABLE":
        stmt = stmt.where(Program.institution_id == reviewer.institution_id)
    if status_filter is not None:
        stmt = stmt.where(EquivalenceDossier.status == status_filter)

    dossiers = list(
        db.scalars(
            stmt.order_by(EquivalenceDossier.updated_at.desc(), EquivalenceDossier.id.desc())
        ).all()
    )
    return [serialize_dossier_summary(dossier) for dossier in dossiers]


def get_review_dossier_detail(
    db: Session,
    dossier_id: int,
    reviewer: User,
) -> EquivalenceDossierDetailOut:
    """Retrieve full detail of a submitted/reviewable dossier for a Responsable or Admin."""
    if reviewer.role not in {"RESPONSABLE", "ADMINISTRATEUR"}:
        raise AppError("Accès réservé aux responsables et administrateurs.", status_code=403, code="forbidden")
    dossier = _ensure_authorized_dossier_actor(db, dossier_id, reviewer)
    return serialize_dossier_detail(dossier)


def decide_equivalence_dossier(
    db: Session,
    dossier_id: int,
    reviewer: User,
    payload: EquivalenceDecisionRequest,
) -> EquivalenceReportOut:
    """Record the final human decision (APPROVED / REJECTED) on an equivalence dossier (SA-72)."""
    if reviewer.role not in {"RESPONSABLE", "ADMINISTRATEUR"}:
        raise AppError(
            "Seul un responsable pédagogique ou administrateur peut prendre la décision finale.",
            status_code=403,
            code="forbidden",
        )

    dossier = _ensure_authorized_dossier_actor(db, dossier_id, reviewer)
    if dossier.status in {"APPROVED", "REJECTED"}:
        raise AppError(
            "Une décision finale a déjà été enregistrée pour ce dossier.",
            status_code=409,
            code="equivalence_decision_already_finalized",
        )

    report = dossier.report
    if report is None:
        report = _upsert_report_record(db, dossier, reviewer)

    report.status = payload.decision
    report.reviewer_id = reviewer.id
    report.decision_comment = payload.decision_comment
    report.decided_at = datetime.now(timezone.utc)
    dossier.status = payload.decision

    db.commit()
    reloaded = _load_dossier_with_relations(db, dossier.id)
    assert reloaded is not None and reloaded.report is not None
    return serialize_report(reloaded.report, reloaded)
