from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from database import get_db
from models.catalog import (
    AdmissionCondition,
    Deadline,
    FeePromotion,
    Institution,
    Program,
    ProgramCourse,
    TuitionFee,
)
from models.user import User
from schemas.catalog import (
    AdmissionConditionOut,
    DeadlineOut,
    InstitutionOut,
    ProgramCourseCreate,
    ProgramCourseImportOut,
    ProgramCourseOut,
    ProgramCourseUpdate,
    ProgramCreate,
    ProgramDetailOut,
    ProgramOut,
    TuitionFeeOut,
    _check_optional_academic_year,
)
from services.auth_service import require_roles
from services.document_extraction import ExtractionError, extract_document
from services.equivalence_extraction import extract_equivalence_data
from services.file_storage import delete_stored_file, save_upload_file, validate_extension

router = APIRouter(prefix="/api", tags=["catalog"])


# =========================================================================
# SA-20 : Gestion des formations et des programmes (Assignée à : YE)
# =========================================================================

@router.get("/institutions", response_model=List[InstitutionOut])
def list_institutions(db: Session = Depends(get_db)):
    """List all participating academic institutions (IIT, ISB)."""
    institutions = db.scalars(select(Institution).order_by(Institution.id)).all()
    return institutions


@router.get("/programs", response_model=List[ProgramOut])
def list_programs(
    institution_id: Optional[str] = Query(None, description="Filtrer par ID ou Code d'institution (ex: 1 ou IIT, ISB)"),
    track: Optional[str] = Query(None, description="Filtrer par cycle: LICENCE, PREPA, INGENIEUR"),
    language: Optional[str] = Query(None, description="Filtrer par langue: FR, EN"),
    active_only: bool = Query(True, description="Uniquement les programmes actifs"),
    db: Session = Depends(get_db),
):
    """List academic programs with flexible filtering."""
    query = select(Program).join(Institution)
    if institution_id:
        if institution_id.isdigit():
            query = query.where(Program.institution_id == int(institution_id))
        else:
            query = query.where(Institution.code == institution_id.upper())
    if track:
        query = query.where(Program.track == track.upper())
    if language:
        query = query.where(Program.language_of_instruction == language.upper())
    if active_only:
        query = query.where(Program.is_active.is_(True))

    programs = db.scalars(query.order_by(Program.id)).all()
    result = []
    for p in programs:
        out = ProgramOut.model_validate(p)
        out.institution_code = p.institution.code
        result.append(out)
    return result


@router.get("/programs/{program_id}", response_model=ProgramDetailOut)
def get_program_detail(program_id: int, db: Session = Depends(get_db)):
    """Get full program details including conditions, fees and deadlines."""
    program = db.scalar(
        select(Program)
        .options(
            selectinload(Program.institution),
            selectinload(Program.admission_conditions),
            selectinload(Program.tuition_fees).selectinload(TuitionFee.promotions),
            selectinload(Program.deadlines),
        )
        .where(Program.id == program_id)
    )
    if not program:
        raise AppError("Programme introuvable", status_code=404, code="program_not_found")

    out = ProgramDetailOut.model_validate(program)
    out.institution_code = program.institution.code
    return out


@router.post("/programs", status_code=status.HTTP_201_CREATED, response_model=ProgramOut)
def create_program(
    req: ProgramCreate,
    current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Create a new program (Restricted to Institution Responsable or Admin)."""
    if current_user.role == "RESPONSABLE" and current_user.institution_id != req.institution_id:
        raise AppError("Accès refusé. Vous ne pouvez gérer que votre propre institution.", status_code=403, code="forbidden_institution")

    existing = db.scalar(select(Program).where(Program.code == req.code))
    if existing:
        raise AppError("Un programme avec ce code existe déjà.", status_code=400, code="program_code_exists")

    prog = Program(**req.model_dump())
    db.add(prog)
    db.commit()
    db.refresh(prog)

    out = ProgramOut.model_validate(prog)
    out.institution_code = prog.institution.code if prog.institution else None
    return out


# =========================================================================
# SA-21 : Consultation des tarifs et conditions d'admission (Assignée à : MB)
# =========================================================================

@router.get("/programs/{program_id}/fees", response_model=List[TuitionFeeOut])
def get_program_fees(
    program_id: int,
    year: str = Query("2026/2027", description="Année académique (ex: 2026/2027)"),
    db: Session = Depends(get_db),
):
    """Get official tuition fees and active promotions for a program."""
    fees = db.scalars(
        select(TuitionFee)
        .options(selectinload(TuitionFee.promotions))
        .where(TuitionFee.program_id == program_id, TuitionFee.academic_year == year)
    ).all()
    return fees


@router.get("/programs/{program_id}/admission-conditions", response_model=List[AdmissionConditionOut])
def get_program_admission_conditions(
    program_id: int,
    year: str = Query("2026/2027", description="Année académique (ex: 2026/2027)"),
    db: Session = Depends(get_db),
):
    """Get official admission criteria and prerequisites for a program."""
    conditions = db.scalars(
        select(AdmissionCondition)
        .where(AdmissionCondition.program_id == program_id, AdmissionCondition.academic_year == year)
    ).all()
    return conditions


@router.get("/programs/{program_id}/deadlines", response_model=List[DeadlineOut])
def get_program_deadlines(
    program_id: int,
    year: str = Query("2026/2027", description="Année académique (ex: 2026/2027)"),
    db: Session = Depends(get_db),
):
    """Get official deadlines (dossier submission, interview, enrollment)."""
    deadlines = db.scalars(
        select(Deadline)
        .where(Deadline.program_id == program_id, Deadline.academic_year == year)
        .order_by(Deadline.deadline_date)
    ).all()
    return deadlines


# =========================================================================
# Référentiel des matières officielles par programme (Prérequis SA-71)
# =========================================================================


def _get_program_for_course_management(db: Session, program_id: int, current_user: User) -> Program:
    program = db.get(Program, program_id)
    if program is None:
        raise AppError("Programme introuvable", status_code=404, code="program_not_found")
    if current_user.role == "RESPONSABLE" and current_user.institution_id != program.institution_id:
        raise AppError(
            "Accès refusé. Vous ne pouvez gérer que votre propre institution.",
            status_code=403,
            code="forbidden_institution",
        )
    return program


@router.get("/programs/{program_id}/courses", response_model=List[ProgramCourseOut])
def list_program_courses(
    program_id: int,
    semester: Optional[str] = Query(None, description="Filtrer par semestre"),
    academic_year: Optional[str] = Query(None, description="Filtrer par année académique"),
    required_only: bool = Query(False, description="Uniquement les matières obligatoires"),
    db: Session = Depends(get_db),
):
    """List official curriculum courses (syllabus, credits, hours, competencies) for a program."""
    if db.get(Program, program_id) is None:
        raise AppError("Programme introuvable", status_code=404, code="program_not_found")
    stmt = select(ProgramCourse).where(ProgramCourse.program_id == program_id)
    if semester:
        stmt = stmt.where(ProgramCourse.semester == semester.strip())
    if academic_year:
        stmt = stmt.where(ProgramCourse.academic_year == academic_year.strip())
    if required_only:
        stmt = stmt.where(ProgramCourse.is_required.is_(True))
    return list(db.scalars(stmt.order_by(ProgramCourse.id)).all())


@router.post(
    "/programs/{program_id}/courses",
    status_code=status.HTTP_201_CREATED,
    response_model=ProgramCourseOut,
)
def create_program_course(
    program_id: int,
    req: ProgramCourseCreate,
    current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Add an official course module to a program curriculum."""
    _get_program_for_course_management(db, program_id, current_user)
    data = req.model_dump()
    if data["hours_total"] is None and (data["hours_lecture"] is not None or data["hours_td_tp"] is not None):
        data["hours_total"] = round((data["hours_lecture"] or 0.0) + (data["hours_td_tp"] or 0.0), 2)

    course = ProgramCourse(program_id=program_id, **data)
    db.add(course)
    db.commit()
    db.refresh(course)
    return ProgramCourseOut.model_validate(course)


@router.post(
    "/programs/{program_id}/courses/import-document",
    status_code=status.HTTP_201_CREATED,
    response_model=ProgramCourseImportOut,
)
async def import_program_courses_from_document(
    program_id: int,
    file: UploadFile = File(...),
    academic_year: Optional[str] = Form(None),
    source: str = Form("OFFICIAL SYLLABUS"),
    replace_existing: bool = Form(False),
    current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Import official program courses from a PDF or DOCX syllabus/curriculum sheet."""
    _get_program_for_course_management(db, program_id, current_user)
    try:
        validated_year = _check_optional_academic_year(academic_year)
    except ValueError as exc:
        raise AppError(str(exc), status_code=400, code="invalid_academic_year") from exc

    cleaned_source = (source or "").strip() or "OFFICIAL SYLLABUS"
    validate_extension(file.filename)

    stored = await save_upload_file(
        file,
        subdir=f"catalog/program-{program_id}",
        verify_signature=True,
    )
    try:
        try:
            extraction = extract_document(stored.storage_path)
        except ExtractionError as exc:
            raise AppError(str(exc), status_code=422, code=exc.code) from exc

        bundle = extract_equivalence_data(extraction, "COURSE_DESCRIPTION")
        if not bundle.courses:
            raise AppError(
                "Aucune matière exploitable n'a pu être extraite de cette maquette.",
                status_code=422,
                code="no_courses_extracted",
            )

        if replace_existing:
            existing_courses = list(
                db.scalars(select(ProgramCourse).where(ProgramCourse.program_id == program_id)).all()
            )
            for existing in existing_courses:
                db.delete(existing)
            db.flush()

        created: List[ProgramCourse] = []
        for item in bundle.courses:
            course_year = validated_year or bundle.metadata.get("detected_academic_year")
            try:
                course_year = _check_optional_academic_year(course_year)
            except ValueError:
                course_year = validated_year

            course = ProgramCourse(
                program_id=program_id,
                code=item.code,
                title=item.title,
                semester=item.semester,
                academic_year=course_year,
                credits=item.credits,
                hours_total=item.hours_total,
                hours_lecture=item.hours_lecture,
                hours_td_tp=item.hours_td_tp,
                description=item.description,
                competencies=list(item.competencies),
                is_required=True,
                source=cleaned_source[:255],
            )
            db.add(course)
            created.append(course)

        db.commit()
        for course in created:
            db.refresh(course)
        return ProgramCourseImportOut(
            imported_count=len(created),
            courses=[ProgramCourseOut.model_validate(c) for c in created],
            warnings=list(extraction.warnings),
        )
    except Exception:
        db.rollback()
        raise
    finally:
        delete_stored_file(stored.relative_path)


@router.patch("/programs/{program_id}/courses/{course_id}", response_model=ProgramCourseOut)
def update_program_course(
    program_id: int,
    course_id: int,
    req: ProgramCourseUpdate,
    current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Update an official course module in a program curriculum."""
    _get_program_for_course_management(db, program_id, current_user)
    course = db.scalar(
        select(ProgramCourse).where(
            ProgramCourse.id == course_id,
            ProgramCourse.program_id == program_id,
        )
    )
    if course is None:
        raise AppError("Matière officielle introuvable.", status_code=404, code="program_course_not_found")

    fields_set = req.model_fields_set
    if "title" in fields_set and not req.title:
        raise AppError("L'intitulé de la matière ne peut pas être vide.", status_code=400, code="invalid_course_title")
    if "source" in fields_set and not req.source:
        raise AppError("La source ne peut pas être vide.", status_code=400, code="invalid_source")

    for field_name in (
        "code",
        "title",
        "semester",
        "academic_year",
        "credits",
        "hours_total",
        "hours_lecture",
        "hours_td_tp",
        "description",
        "is_required",
        "source",
    ):
        if field_name in fields_set:
            setattr(course, field_name, getattr(req, field_name))
    if "competencies" in fields_set:
        course.competencies = req.competencies or []

    db.commit()
    db.refresh(course)
    return ProgramCourseOut.model_validate(course)


@router.delete("/programs/{program_id}/courses/{course_id}")
def delete_program_course(
    program_id: int,
    course_id: int,
    current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Delete an official course module from a program curriculum."""
    _get_program_for_course_management(db, program_id, current_user)
    course = db.scalar(
        select(ProgramCourse).where(
            ProgramCourse.id == course_id,
            ProgramCourse.program_id == program_id,
        )
    )
    if course is None:
        raise AppError("Matière officielle introuvable.", status_code=404, code="program_course_not_found")
    db.delete(course)
    db.commit()
    return {"deleted_course_id": course_id}
