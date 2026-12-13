"""Business service for the interview question bank and grading criteria (SA-78)."""

from typing import Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from models.catalog import Program
from models.interview_bank import (
    InterviewEvaluationCriterion,
    InterviewQuestion,
    InterviewQuestionCriterion,
)
from models.user import User
from schemas.interview_bank import (
    DIFFICULTY_LABELS,
    QUESTION_TYPE_LABELS,
    InterviewBankSummaryOut,
    InterviewCriterionCreate,
    InterviewCriterionOut,
    InterviewCriterionUpdate,
    InterviewQuestionCreate,
    InterviewQuestionOut,
    InterviewQuestionUpdate,
    QuestionCriterionLinkIn,
    QuestionCriterionLinkOut,
    normalize_difficulty,
    normalize_language,
    normalize_question_type,
)

_MANAGER_ROLES = {"RESPONSABLE", "ADMINISTRATEUR"}


def _ensure_program_access(db: Session, program_id: int, actor: User) -> Program:
    if actor.role not in _MANAGER_ROLES:
        raise AppError(
            "Accès réservé aux responsables et administrateurs.",
            status_code=403,
            code="forbidden",
        )
    program = db.scalar(
        select(Program)
        .options(selectinload(Program.institution))
        .where(Program.id == program_id)
    )
    if program is None:
        raise AppError("Formation introuvable.", status_code=404, code="program_not_found")
    if actor.role == "RESPONSABLE" and actor.institution_id != program.institution_id:
        raise AppError(
            "Accès refusé : vous ne pouvez gérer que la banque d'entretien de votre institution.",
            status_code=403,
            code="forbidden_institution",
        )
    return program


def _validate_rubric_against_max(rubric_levels: List[Dict], max_score: float) -> None:
    for lvl in rubric_levels:
        if float(lvl["max_score"]) > max_score:
            raise AppError(
                f"Le palier '{lvl['label']}' ({lvl['max_score']}) dépasse le barème maximal ({max_score}).",
                status_code=400,
                code="invalid_rubric_range",
            )


def _serialize_criterion(criterion: InterviewEvaluationCriterion) -> InterviewCriterionOut:
    return InterviewCriterionOut(
        id=criterion.id,
        program_id=criterion.program_id,
        code=criterion.code,
        name=criterion.name,
        description=criterion.description,
        max_score=float(criterion.max_score),
        weight=float(criterion.weight),
        rubric_levels=list(criterion.rubric_levels or []),
        display_order=criterion.display_order,
        is_active=criterion.is_active,
        created_at=criterion.created_at,
        updated_at=criterion.updated_at,
    )


def _load_question(db: Session, question_id: int) -> Optional[InterviewQuestion]:
    return db.scalar(
        select(InterviewQuestion)
        .options(
            selectinload(InterviewQuestion.program),
            selectinload(InterviewQuestion.criterion_links).selectinload(InterviewQuestionCriterion.criterion),
        )
        .where(InterviewQuestion.id == question_id)
    )


def _serialize_question(question: InterviewQuestion) -> InterviewQuestionOut:
    criteria_out = [
        QuestionCriterionLinkOut(
            criterion_id=link.criterion_id,
            criterion_code=link.criterion.code,
            criterion_name=link.criterion.name,
            criterion_max_score=float(link.criterion.max_score),
            weight=float(link.weight),
            notes=link.notes,
        )
        for link in question.criterion_links
        if link.criterion is not None
    ]
    return InterviewQuestionOut(
        id=question.id,
        program_id=question.program_id,
        program_code=question.program.code if question.program is not None else None,
        topic=question.topic,
        question_text=question.question_text,
        reference_answer=question.reference_answer,
        key_points=list(question.key_points or []),
        difficulty=question.difficulty,
        difficulty_label=DIFFICULTY_LABELS.get(question.difficulty, question.difficulty),
        question_type=question.question_type,
        question_type_label=QUESTION_TYPE_LABELS.get(question.question_type, question.question_type),
        language=question.language,
        max_score=float(question.max_score),
        expected_duration_minutes=question.expected_duration_minutes,
        evaluation_rubric=question.evaluation_rubric,
        tags=list(question.tags or []),
        is_active=question.is_active,
        criteria=criteria_out,
        created_at=question.created_at,
        updated_at=question.updated_at,
    )


def _sync_question_criteria(
    db: Session,
    question: InterviewQuestion,
    program_id: int,
    links: List[QuestionCriterionLinkIn],
) -> None:
    if not links:
        question.criterion_links.clear()
        return

    ids = [item.criterion_id for item in links]
    rows = {
        row.id: row
        for row in db.scalars(
            select(InterviewEvaluationCriterion).where(InterviewEvaluationCriterion.id.in_(ids))
        ).all()
    }

    for item in links:
        crit = rows.get(item.criterion_id)
        if crit is None:
            raise AppError(
                f"Critère d'évaluation #{item.criterion_id} introuvable.",
                status_code=404,
                code="criterion_not_found",
            )
        if crit.program_id != program_id:
            raise AppError(
                f"Le critère #{item.criterion_id} n'appartient pas à cette formation.",
                status_code=400,
                code="criterion_program_mismatch",
            )
        if not crit.is_active:
            raise AppError(
                f"Le critère #{item.criterion_id} est désactivé.",
                status_code=400,
                code="criterion_inactive",
            )

    question.criterion_links.clear()
    db.flush()
    for item in links:
        question.criterion_links.append(
            InterviewQuestionCriterion(
                criterion_id=item.criterion_id,
                weight=item.weight,
                notes=item.notes,
            )
        )


def _ensure_unique_criterion_code(
    db: Session,
    program_id: int,
    code: Optional[str],
    *,
    exclude_id: Optional[int] = None,
) -> None:
    if not code:
        return
    stmt = select(InterviewEvaluationCriterion).where(
        InterviewEvaluationCriterion.program_id == program_id,
        InterviewEvaluationCriterion.code == code,
    )
    if exclude_id is not None:
        stmt = stmt.where(InterviewEvaluationCriterion.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise AppError(
            f"Un critère avec le code '{code}' existe déjà pour cette formation.",
            status_code=409,
            code="criterion_code_exists",
        )


# ---------------------------------------------------------------------------
# Criteria CRUD
# ---------------------------------------------------------------------------


def list_program_criteria(
    db: Session,
    program_id: int,
    actor: User,
    *,
    active_only: bool = True,
) -> List[InterviewCriterionOut]:
    _ensure_program_access(db, program_id, actor)
    stmt = select(InterviewEvaluationCriterion).where(
        InterviewEvaluationCriterion.program_id == program_id
    )
    if active_only:
        stmt = stmt.where(InterviewEvaluationCriterion.is_active.is_(True))
    rows = db.scalars(
        stmt.order_by(
            InterviewEvaluationCriterion.display_order,
            InterviewEvaluationCriterion.id,
        )
    ).all()
    return [_serialize_criterion(c) for c in rows]


def create_program_criterion(
    db: Session,
    program_id: int,
    actor: User,
    payload: InterviewCriterionCreate,
) -> InterviewCriterionOut:
    _ensure_program_access(db, program_id, actor)
    _ensure_unique_criterion_code(db, program_id, payload.code)

    criterion = InterviewEvaluationCriterion(
        program_id=program_id,
        code=payload.code,
        name=payload.name,
        description=payload.description,
        max_score=payload.max_score,
        weight=payload.weight,
        rubric_levels=[lvl.model_dump() for lvl in payload.rubric_levels],
        display_order=payload.display_order,
        is_active=payload.is_active,
        created_by_id=actor.id,
    )
    db.add(criterion)
    db.commit()
    db.refresh(criterion)
    return _serialize_criterion(criterion)


def update_criterion(
    db: Session,
    criterion_id: int,
    actor: User,
    payload: InterviewCriterionUpdate,
) -> InterviewCriterionOut:
    criterion = db.get(InterviewEvaluationCriterion, criterion_id)
    if criterion is None:
        raise AppError("Critère d'évaluation introuvable.", status_code=404, code="criterion_not_found")
    _ensure_program_access(db, criterion.program_id, actor)

    fields_set = payload.model_fields_set
    for required_field in ("name", "max_score", "weight", "display_order", "is_active"):
        if required_field in fields_set and getattr(payload, required_field) is None:
            raise AppError(
                f"Le champ '{required_field}' ne peut pas être vide.",
                status_code=400,
                code="invalid_criterion_field",
            )

    if "code" in fields_set:
        _ensure_unique_criterion_code(db, criterion.program_id, payload.code, exclude_id=criterion.id)
        criterion.code = payload.code

    target_max = float(payload.max_score) if "max_score" in fields_set and payload.max_score is not None else float(criterion.max_score)
    target_rubric = (
        [lvl.model_dump() for lvl in payload.rubric_levels]
        if "rubric_levels" in fields_set and payload.rubric_levels is not None
        else (
            []
            if "rubric_levels" in fields_set
            else list(criterion.rubric_levels or [])
        )
    )
    _validate_rubric_against_max(target_rubric, target_max)

    for field_name in ("name", "description", "max_score", "weight", "display_order", "is_active"):
        if field_name in fields_set:
            setattr(criterion, field_name, getattr(payload, field_name))
    if "rubric_levels" in fields_set:
        criterion.rubric_levels = target_rubric

    db.commit()
    db.refresh(criterion)
    return _serialize_criterion(criterion)


def delete_criterion(db: Session, criterion_id: int, actor: User) -> int:
    criterion = db.get(InterviewEvaluationCriterion, criterion_id)
    if criterion is None:
        raise AppError("Critère d'évaluation introuvable.", status_code=404, code="criterion_not_found")
    _ensure_program_access(db, criterion.program_id, actor)
    db.delete(criterion)
    db.commit()
    return criterion_id


# ---------------------------------------------------------------------------
# Questions CRUD
# ---------------------------------------------------------------------------


def list_program_questions(
    db: Session,
    program_id: int,
    actor: User,
    *,
    difficulty: Optional[str] = None,
    question_type: Optional[str] = None,
    language: Optional[str] = None,
    topic: Optional[str] = None,
    active_only: bool = True,
) -> List[InterviewQuestionOut]:
    _ensure_program_access(db, program_id, actor)
    stmt = (
        select(InterviewQuestion)
        .options(
            selectinload(InterviewQuestion.program),
            selectinload(InterviewQuestion.criterion_links).selectinload(InterviewQuestionCriterion.criterion),
        )
        .where(InterviewQuestion.program_id == program_id)
    )
    if difficulty:
        norm_diff = normalize_difficulty(difficulty)
        if norm_diff not in DIFFICULTY_LABELS:
            raise AppError("Niveau de difficulté invalide (EASY, MEDIUM, HARD).", status_code=400, code="invalid_difficulty")
        stmt = stmt.where(InterviewQuestion.difficulty == norm_diff)
    if question_type:
        norm_type = normalize_question_type(question_type)
        if norm_type not in QUESTION_TYPE_LABELS:
            raise AppError(
                "Type de question invalide (TECHNICAL, MOTIVATION, GENERAL, CASE_STUDY).",
                status_code=400,
                code="invalid_question_type",
            )
        stmt = stmt.where(InterviewQuestion.question_type == norm_type)
    if language:
        norm_lang = normalize_language(language)
        if norm_lang not in {"FR", "EN", "AR"}:
            raise AppError("Langue invalide (FR, EN, AR).", status_code=400, code="invalid_language")
        stmt = stmt.where(InterviewQuestion.language == norm_lang)
    if topic:
        stmt = stmt.where(InterviewQuestion.topic.ilike(f"%{topic.strip()}%"))
    if active_only:
        stmt = stmt.where(InterviewQuestion.is_active.is_(True))

    rows = db.scalars(stmt.order_by(InterviewQuestion.id)).all()
    return [_serialize_question(q) for q in rows]


def get_question_detail(db: Session, question_id: int, actor: User) -> InterviewQuestionOut:
    question = _load_question(db, question_id)
    if question is None:
        raise AppError("Question introuvable.", status_code=404, code="question_not_found")
    _ensure_program_access(db, question.program_id, actor)
    return _serialize_question(question)


def create_program_question(
    db: Session,
    program_id: int,
    actor: User,
    payload: InterviewQuestionCreate,
) -> InterviewQuestionOut:
    _ensure_program_access(db, program_id, actor)

    question = InterviewQuestion(
        program_id=program_id,
        topic=payload.topic,
        question_text=payload.question_text,
        reference_answer=payload.reference_answer,
        key_points=list(payload.key_points),
        difficulty=payload.difficulty,
        question_type=payload.question_type,
        language=payload.language,
        max_score=payload.max_score,
        expected_duration_minutes=payload.expected_duration_minutes,
        evaluation_rubric=payload.evaluation_rubric,
        tags=list(payload.tags),
        is_active=payload.is_active,
        created_by_id=actor.id,
    )
    db.add(question)
    db.flush()
    _sync_question_criteria(db, question, program_id, payload.criterion_links)
    db.commit()

    loaded = _load_question(db, question.id)
    return _serialize_question(loaded)


def update_question(
    db: Session,
    question_id: int,
    actor: User,
    payload: InterviewQuestionUpdate,
) -> InterviewQuestionOut:
    question = _load_question(db, question_id)
    if question is None:
        raise AppError("Question introuvable.", status_code=404, code="question_not_found")
    _ensure_program_access(db, question.program_id, actor)

    fields_set = payload.model_fields_set
    for required_field in ("question_text", "reference_answer", "difficulty", "question_type", "language", "max_score", "is_active"):
        if required_field in fields_set and getattr(payload, required_field) is None:
            raise AppError(
                f"Le champ '{required_field}' ne peut pas être vide.",
                status_code=400,
                code="invalid_question_field",
            )

    for field_name in (
        "topic",
        "question_text",
        "reference_answer",
        "difficulty",
        "question_type",
        "language",
        "max_score",
        "expected_duration_minutes",
        "evaluation_rubric",
        "is_active",
    ):
        if field_name in fields_set:
            setattr(question, field_name, getattr(payload, field_name))

    if "key_points" in fields_set:
        question.key_points = list(payload.key_points or [])
    if "tags" in fields_set:
        question.tags = list(payload.tags or [])
    if "criterion_links" in fields_set:
        _sync_question_criteria(db, question, question.program_id, payload.criterion_links or [])

    db.commit()
    loaded = _load_question(db, question.id)
    return _serialize_question(loaded)


def delete_question(db: Session, question_id: int, actor: User) -> int:
    question = db.get(InterviewQuestion, question_id)
    if question is None:
        raise AppError("Question introuvable.", status_code=404, code="question_not_found")
    _ensure_program_access(db, question.program_id, actor)
    db.delete(question)
    db.commit()
    return question_id


# ---------------------------------------------------------------------------
# Program bank summary (readiness check for SA-79 / SA-80)
# ---------------------------------------------------------------------------


def get_program_bank_summary(db: Session, program_id: int, actor: User) -> InterviewBankSummaryOut:
    program = _ensure_program_access(db, program_id, actor)

    criteria_rows = db.scalars(
        select(InterviewEvaluationCriterion)
        .where(InterviewEvaluationCriterion.program_id == program_id)
        .order_by(InterviewEvaluationCriterion.display_order, InterviewEvaluationCriterion.id)
    ).all()
    question_rows = db.scalars(
        select(InterviewQuestion)
        .where(InterviewQuestion.program_id == program_id)
        .order_by(InterviewQuestion.id)
    ).all()

    active_criteria = [c for c in criteria_rows if c.is_active]
    active_questions = [q for q in question_rows if q.is_active]

    by_difficulty: Dict[str, int] = {"EASY": 0, "MEDIUM": 0, "HARD": 0}
    by_type: Dict[str, int] = {"TECHNICAL": 0, "MOTIVATION": 0, "GENERAL": 0, "CASE_STUDY": 0}
    by_language: Dict[str, int] = {"FR": 0, "EN": 0, "AR": 0}
    topics: List[str] = []
    seen_topics = set()

    for q in active_questions:
        by_difficulty[q.difficulty] = by_difficulty.get(q.difficulty, 0) + 1
        by_type[q.question_type] = by_type.get(q.question_type, 0) + 1
        by_language[q.language] = by_language.get(q.language, 0) + 1
        if q.topic:
            key = q.topic.strip().lower()
            if key not in seen_topics:
                seen_topics.add(key)
                topics.append(q.topic.strip())

    return InterviewBankSummaryOut(
        program_id=program.id,
        program_code=program.code,
        program_name=program.name_fr,
        institution_code=program.institution.code,
        total_criteria=len(criteria_rows),
        active_criteria=len(active_criteria),
        total_criteria_weight=round(sum(float(c.weight) for c in active_criteria), 2),
        total_criteria_max_score=round(sum(float(c.max_score) for c in active_criteria), 2),
        total_questions=len(question_rows),
        active_questions=len(active_questions),
        by_difficulty=by_difficulty,
        by_type=by_type,
        by_language=by_language,
        topics=topics,
        criteria=[_serialize_criterion(c) for c in criteria_rows],
        is_ready_for_interview=bool(active_criteria and active_questions),
    )
