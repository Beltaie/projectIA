"""Business service for conducting sequential interactive interviews (SA-79)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from models.application import Application, InterviewSlot
from models.catalog import Program, ProgramCourse
from models.interview_bank import InterviewEvaluationCriterion, InterviewQuestion
from models.interview_session import InteractiveInterviewSession, InterviewSessionTurn
from models.user import User
from schemas.interview_bank import (
    DIFFICULTY_LABELS,
    QUESTION_TYPE_LABELS,
    normalize_question_type,
)
from schemas.interview_session import (
    InteractiveAnswerRequest,
    InteractiveAnswerResponse,
    InteractiveInterviewDetailOut,
    InteractiveInterviewSessionSummaryOut,
    InteractiveInterviewStartRequest,
    InterviewTurnOut,
    SESSION_STATUS_LABELS,
)
from services.llm_service import get_llm_service

logger = logging.getLogger(__name__)

_ELIGIBLE_APP_STATUSES = {
    "SUBMITTED",
    "UNDER_REVIEW",
    "INTERVIEW_REQUIRED",
    "WAITLISTED",
}
_MANAGER_ROLES = {"RESPONSABLE", "ADMINISTRATEUR"}


def _load_session(db: Session, session_id: int) -> Optional[InteractiveInterviewSession]:
    return db.scalar(
        select(InteractiveInterviewSession)
        .options(
            selectinload(InteractiveInterviewSession.application),
            selectinload(InteractiveInterviewSession.program).selectinload(Program.institution),
            selectinload(InteractiveInterviewSession.turns),
        )
        .where(InteractiveInterviewSession.id == session_id)
    )


def _serialize_session(session: InteractiveInterviewSession) -> InteractiveInterviewSessionSummaryOut:
    total = session.total_questions or 0
    answered = session.answered_questions or 0
    progress = round((answered / total) * 100.0, 2) if total > 0 else 0.0
    return InteractiveInterviewSessionSummaryOut(
        id=session.id,
        session_number=session.session_number,
        application_id=session.application_id,
        application_number=session.application.application_number if session.application else None,
        program_id=session.program_id,
        program_code=session.program.code if session.program else None,
        program_name=session.program.name_fr if session.program else None,
        interview_slot_id=session.interview_slot_id,
        status=session.status,
        status_label=SESSION_STATUS_LABELS.get(session.status, session.status),
        language=session.language,
        generation_mode=session.generation_mode,
        total_questions=total,
        current_question_order=session.current_question_order,
        answered_questions=answered,
        progress_percent=progress,
        started_at=session.started_at,
        completed_at=session.completed_at,
    )


def _serialize_turn(
    turn: InterviewSessionTurn,
    *,
    include_expected_answers: bool = False,
) -> InterviewTurnOut:
    return InterviewTurnOut(
        id=turn.id,
        question_order=turn.question_order,
        bank_question_id=turn.bank_question_id,
        question_source=turn.question_source,
        topic=turn.topic,
        difficulty=turn.difficulty,
        difficulty_label=DIFFICULTY_LABELS.get(turn.difficulty, turn.difficulty),
        question_type=turn.question_type,
        question_type_label=QUESTION_TYPE_LABELS.get(turn.question_type, turn.question_type),
        question_text=turn.question_text,
        max_score=float(turn.max_score),
        candidate_answer=turn.candidate_answer,
        answer_status=turn.answer_status,
        asked_at=turn.asked_at,
        answered_at=turn.answered_at,
        expected_reference_answer=turn.expected_reference_answer if include_expected_answers else None,
        expected_key_points=list(turn.expected_key_points or []) if include_expected_answers else [],
    )


def _desired_difficulty(order: int, total: int) -> str:
    ratio = order / max(total, 1)
    if ratio <= 0.35:
        return "EASY"
    if ratio <= 0.75:
        return "MEDIUM"
    return "HARD"


def _desired_question_type(order: int, prior_turns: List[InterviewSessionTurn]) -> str:
    if order == 1:
        return "MOTIVATION"
    used_types = {t.question_type for t in prior_turns}
    for candidate_type in ("TECHNICAL", "CASE_STUDY", "GENERAL", "MOTIVATION"):
        if candidate_type not in used_types:
            return candidate_type
    return "TECHNICAL"


def _select_bank_question(
    db: Session,
    *,
    program_id: int,
    language: str,
    order: int,
    total: int,
    prior_turns: List[InterviewSessionTurn],
) -> Optional[InterviewQuestion]:
    used_ids = {t.bank_question_id for t in prior_turns if t.bank_question_id is not None}
    stmt = (
        select(InterviewQuestion)
        .where(
            InterviewQuestion.program_id == program_id,
            InterviewQuestion.is_active.is_(True),
        )
        .order_by(InterviewQuestion.id)
    )
    if used_ids:
        stmt = stmt.where(InterviewQuestion.id.not_in(used_ids))
    candidates = list(db.scalars(stmt).all())
    if not candidates:
        return None

    target_diff = _desired_difficulty(order, total)
    target_type = _desired_question_type(order, prior_turns)
    used_topics = {(t.topic or "").strip().lower() for t in prior_turns if t.topic}

    def _score_candidate(q: InterviewQuestion) -> Tuple[int, int, int, int, int]:
        lang_match = 1 if q.language == language else 0
        type_match = 1 if q.question_type == target_type else 0
        diff_match = 1 if q.difficulty == target_diff else 0
        fresh_topic = 1 if (q.topic and q.topic.strip().lower() not in used_topics) else 0
        return (lang_match, type_match, diff_match, fresh_topic, -q.id)

    return max(candidates, key=_score_candidate)


def _extract_json_block(raw_text: str) -> Optional[Dict[str, Any]]:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    candidate = fenced.group(1) if fenced else cleaned
    brace = re.search(r"\{.*\}", candidate, re.DOTALL)
    if not brace:
        return None
    try:
        parsed = json.loads(brace.group(0))
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def _build_adaptive_template_question(
    db: Session,
    *,
    program: Program,
    language: str,
    order: int,
    total: int,
    prior_turns: List[InterviewSessionTurn],
) -> Dict[str, Any]:
    """Generate a deterministic, program-grounded question when bank items or LLM are unavailable."""
    difficulty = _desired_difficulty(order, total)
    qtype = _desired_question_type(order, prior_turns)
    asked_texts = {t.question_text.strip().lower() for t in prior_turns}
    used_topics = {(t.topic or "").strip().lower() for t in prior_turns if t.topic}

    courses = list(
        db.scalars(
            select(ProgramCourse)
            .where(ProgramCourse.program_id == program.id)
            .order_by(ProgramCourse.id)
        ).all()
    )
    criteria = list(
        db.scalars(
            select(InterviewEvaluationCriterion)
            .where(
                InterviewEvaluationCriterion.program_id == program.id,
                InterviewEvaluationCriterion.is_active.is_(True),
            )
            .order_by(InterviewEvaluationCriterion.display_order, InterviewEvaluationCriterion.id)
        ).all()
    )

    unused_course = next((c for c in courses if c.title.strip().lower() not in used_topics), None)
    unused_criterion = next((c for c in criteria if c.name.strip().lower() not in used_topics), None)

    if order == 1 or qtype == "MOTIVATION":
        q_text = (
            f"Why do you want to join {program.name_fr} ({program.code}) and how does it fit your career goals?"
            if language == "EN"
            else f"Pourquoi souhaitez-vous intégrer la formation {program.name_fr} ({program.code}) et quel est votre projet professionnel ?"
        )
        if q_text.strip().lower() not in asked_texts:
            return {
                "topic": "Motivation & Projet professionnel",
                "question_type": "MOTIVATION",
                "difficulty": "EASY",
                "question_text": q_text,
                "expected_reference_answer": (
                    f"Explication cohérente de l'intérêt pour {program.name_fr}, des acquis préalables et des débouchés visés."
                ),
                "expected_key_points": [
                    "Cohérence du parcours",
                    f"Connaissance de {program.code}",
                    "Objectif professionnel précis",
                ],
                "max_score": 10.0,
            }

    if unused_course is not None:
        comp_hint = ", ".join(unused_course.competencies[:3]) if unused_course.competencies else "fondamentaux"
        q_text = (
            f"Regarding '{unused_course.title}' ({comp_hint}), can you explain a concrete concept or project you have worked on?"
            if language == "EN"
            else f"Dans le cadre de la matière « {unused_course.title} » ({comp_hint}), quel concept clé ou projet concret maîtrisez-vous le mieux et comment l'avez-vous appliqué ?"
        )
        if q_text.strip().lower() not in asked_texts:
            return {
                "topic": unused_course.title[:100],
                "question_type": "TECHNICAL" if qtype == "MOTIVATION" else qtype,
                "difficulty": difficulty,
                "question_text": q_text,
                "expected_reference_answer": (
                    f"Définition claire liée à {unused_course.title} et illustration par un exemple pratique."
                ),
                "expected_key_points": list(unused_course.competencies[:4]) or [unused_course.title],
                "max_score": 10.0,
            }

    if unused_criterion is not None:
        desc_hint = f" ({unused_criterion.description})" if unused_criterion.description else ""
        q_text = (
            f"En lien avec le critère « {unused_criterion.name} »{desc_hint}, décrivez une situation concrète où vous avez dû résoudre un problème complexe pour la formation {program.code}."
        )
        if q_text.strip().lower() not in asked_texts:
            return {
                "topic": unused_criterion.name[:100],
                "question_type": "CASE_STUDY" if difficulty == "HARD" else "GENERAL",
                "difficulty": difficulty,
                "question_text": q_text,
                "expected_reference_answer": (
                    f"Démarche structurée démontrant {unused_criterion.name.lower()} avec analyse et résultat mesurable."
                ),
                "expected_key_points": [unused_criterion.name, "Méthodologie", "Résultat obtenu"],
                "max_score": float(unused_criterion.max_score),
            }

    fallback_prompts = [
        (
            "Méthodologie de résolution de problèmes",
            "CASE_STUDY",
            f"Face à une difficulté technique imprévue dans un projet de {program.name_fr}, quelle démarche adoptez-vous pour diagnostiquer et corriger le problème ?",
        ),
        (
            "Travail en équipe",
            "GENERAL",
            "Racontez un travail en équipe difficile que vous avez mené et comment vous avez géré les désaccords ou délais.",
        ),
        (
            "Préparation académique",
            "TECHNICAL",
            f"Quelles compétences acquises jusqu'ici vous préparent le mieux à réussir en {program.name_fr} ({program.code}) ?",
        ),
    ]
    for topic, q_t, text in fallback_prompts:
        if text.strip().lower() not in asked_texts:
            return {
                "topic": topic,
                "question_type": q_t,
                "difficulty": difficulty,
                "question_text": text,
                "expected_reference_answer": f"Réponse argumentée et illustrée adaptée à {program.name_fr}.",
                "expected_key_points": [topic, "Illustration concrète", "Clarté d'exposition"],
                "max_score": 10.0,
            }

    return {
        "topic": f"Question complémentaire {order}",
        "question_type": qtype,
        "difficulty": difficulty,
        "question_text": (
            f"Question {order}/{total} : Pouvez-vous approfondir un aspect clé de votre préparation pour {program.name_fr} ({program.code}) ?"
        ),
        "expected_reference_answer": f"Approfondissement pertinent et structuré pour {program.name_fr}.",
        "expected_key_points": ["Argumentation", "Pertinence"],
        "max_score": 10.0,
    }


async def _generate_question_via_llm(
    db: Session,
    *,
    program: Program,
    language: str,
    order: int,
    total: int,
    prior_turns: List[InterviewSessionTurn],
) -> Optional[Dict[str, Any]]:
    difficulty = _desired_difficulty(order, total)
    qtype = _desired_question_type(order, prior_turns)
    courses = list(
        db.scalars(
            select(ProgramCourse.title)
            .where(ProgramCourse.program_id == program.id)
            .order_by(ProgramCourse.id)
        ).all()
    )
    criteria = list(
        db.scalars(
            select(InterviewEvaluationCriterion.name)
            .where(
                InterviewEvaluationCriterion.program_id == program.id,
                InterviewEvaluationCriterion.is_active.is_(True),
            )
            .order_by(InterviewEvaluationCriterion.display_order)
        ).all()
    )
    prior_summary = "\n".join(
        f"- Q{t.question_order}: {t.question_text} | Réponse: {(t.candidate_answer or '(passée)')[:160]}"
        for t in prior_turns[-4:]
    ) or "Aucune question posée pour le moment."

    prompt = (
        "Tu es un membre du jury d'admission de SmartCampus (IIT / ISB, Sfax).\n"
        f"Formation visée : {program.name_fr} ({program.code}).\n"
        f"Matières du programme : {', '.join(courses[:8]) if courses else 'Non précisées'}.\n"
        f"Critères d'évaluation : {', '.join(criteria[:6]) if criteria else 'Motivation, Technique, Clarté'}.\n"
        f"Question demandée : #{order}/{total}, difficulté={difficulty}, type={qtype}, langue={language}.\n"
        f"Historique récent de l'entretien :\n{prior_summary}\n\n"
        "Génère UNE nouvelle question d'entretien différente des précédentes au format JSON strict :\n"
        '{"question_text": "...", "topic": "...", "question_type": "'
        + qtype
        + '", "expected_reference_answer": "...", "expected_key_points": ["..."]}'
    )
    try:
        res = await get_llm_service().generate_chat_reply(prompt, language=language.lower(), history=None)
        parsed = _extract_json_block(res.get("answer", ""))
        if not parsed:
            return None
        q_text = " ".join(str(parsed.get("question_text") or "").split())
        if len(q_text) < 8:
            return None
        if any(q_text.lower() == t.question_text.strip().lower() for t in prior_turns):
            return None
        parsed_type = normalize_question_type(parsed.get("question_type"))
        if parsed_type not in QUESTION_TYPE_LABELS:
            parsed_type = qtype
        key_points = [
            str(item).strip()
            for item in (parsed.get("expected_key_points") or [])
            if str(item).strip()
        ][:8]
        return {
            "topic": (str(parsed.get("topic") or "").strip()[:100]) or None,
            "question_type": parsed_type,
            "difficulty": difficulty,
            "question_text": q_text,
            "expected_reference_answer": (str(parsed.get("expected_reference_answer") or "").strip()) or None,
            "expected_key_points": key_points,
            "max_score": 10.0,
        }
    except Exception as exc:
        logger.warning("Local Ollama question generation skipped (fallback template): %s", exc)
        return None


async def _materialize_next_turn(
    db: Session,
    *,
    session: InteractiveInterviewSession,
    program: Program,
    order: int,
    prior_turns: List[InterviewSessionTurn],
    use_llm: bool,
) -> InterviewSessionTurn:
    bank_q: Optional[InterviewQuestion] = None
    if session.generation_mode in {"BANK_ONLY", "BANK_FIRST"}:
        bank_q = _select_bank_question(
            db,
            program_id=program.id,
            language=session.language,
            order=order,
            total=session.total_questions,
            prior_turns=prior_turns,
        )

    if bank_q is not None:
        return InterviewSessionTurn(
            session_id=session.id,
            question_order=order,
            bank_question_id=bank_q.id,
            question_source="BANK",
            topic=bank_q.topic,
            difficulty=bank_q.difficulty,
            question_type=bank_q.question_type,
            question_text=bank_q.question_text,
            expected_reference_answer=bank_q.reference_answer,
            expected_key_points=list(bank_q.key_points or []),
            max_score=float(bank_q.max_score),
            answer_status="ASKED",
        )

    if session.generation_mode == "BANK_ONLY":
        raise AppError(
            "Plus aucune question disponible dans la banque pour cette formation.",
            status_code=400,
            code="interview_bank_exhausted",
        )

    generated: Optional[Dict[str, Any]] = None
    source = "ADAPTIVE_TEMPLATE"
    if use_llm:
        generated = await _generate_question_via_llm(
            db,
            program=program,
            language=session.language,
            order=order,
            total=session.total_questions,
            prior_turns=prior_turns,
        )
        if generated is not None:
            source = "LLM"

    if generated is None:
        generated = _build_adaptive_template_question(
            db,
            program=program,
            language=session.language,
            order=order,
            total=session.total_questions,
            prior_turns=prior_turns,
        )

    return InterviewSessionTurn(
        session_id=session.id,
        question_order=order,
        bank_question_id=None,
        question_source=source,
        topic=generated.get("topic"),
        difficulty=generated["difficulty"],
        question_type=generated["question_type"],
        question_text=generated["question_text"],
        expected_reference_answer=generated.get("expected_reference_answer"),
        expected_key_points=list(generated.get("expected_key_points") or []),
        max_score=float(generated.get("max_score") or 10.0),
        answer_status="ASKED",
    )


def _resolve_candidate_application(
    db: Session,
    candidate: User,
    application_id: Optional[int],
) -> Application:
    if application_id is not None:
        app = db.scalar(
            select(Application)
            .options(selectinload(Application.program).selectinload(Program.institution))
            .where(Application.id == application_id)
        )
        if app is None:
            raise AppError("Candidature introuvable.", status_code=404, code="application_not_found")
        if app.candidate_id != candidate.id:
            raise AppError("Accès refusé à cette candidature.", status_code=403, code="forbidden")
        if app.status not in _ELIGIBLE_APP_STATUSES:
            raise AppError(
                "Cette candidature n'est pas éligible à un entretien interactif.",
                status_code=409,
                code="application_not_eligible_for_interview",
            )
        return app

    eligible = list(
        db.scalars(
            select(Application)
            .options(selectinload(Application.program).selectinload(Program.institution))
            .where(
                Application.candidate_id == candidate.id,
                Application.status.in_(_ELIGIBLE_APP_STATUSES),
            )
            .order_by(Application.id.desc())
        ).all()
    )
    if not eligible:
        raise AppError(
            "Vous devez d'abord soumettre une préinscription avant de passer un entretien interactif.",
            status_code=400,
            code="no_eligible_application",
        )
    if len(eligible) > 1:
        app_list = ", ".join(f"{a.application_number} ({a.program.code})" for a in eligible[:6])
        raise AppError(
            f"Plusieurs candidatures éligibles trouvées ({app_list}). Précisez application_id.",
            status_code=400,
            code="application_selection_required",
        )
    return eligible[0]


async def start_or_resume_interactive_interview(
    db: Session,
    actor: User,
    payload: InteractiveInterviewStartRequest,
) -> InteractiveInterviewDetailOut:
    if actor.role != "CANDIDAT":
        raise AppError(
            "Seuls les candidats peuvent démarrer un entretien interactif.",
            status_code=403,
            code="forbidden",
        )

    app = _resolve_candidate_application(db, actor, payload.application_id)

    # Resume existing active session seamlessly instead of creating a duplicate.
    existing_active = db.scalar(
        select(InteractiveInterviewSession).where(
            InteractiveInterviewSession.application_id == app.id,
            InteractiveInterviewSession.status == "IN_PROGRESS",
        )
    )
    if existing_active is not None:
        loaded = _load_session(db, existing_active.id)
        turns_out = [_serialize_turn(t, include_expected_answers=False) for t in loaded.turns]
        pending_turn = next((t for t in turns_out if t.answer_status == "ASKED"), None)
        return InteractiveInterviewDetailOut(
            session=_serialize_session(loaded),
            resumed=True,
            current_question=pending_turn,
            turns=turns_out,
        )

    slot_id = payload.interview_slot_id
    if slot_id is not None:
        slot = db.get(InterviewSlot, slot_id)
        if slot is None:
            raise AppError("Créneau d'entretien introuvable.", status_code=404, code="interview_slot_not_found")
        if slot.application_id != app.id:
            raise AppError(
                "Ce créneau n'est pas associé à la candidature sélectionnée.",
                status_code=400,
                code="slot_application_mismatch",
            )
    else:
        linked_slot = db.scalar(
            select(InterviewSlot).where(
                InterviewSlot.application_id == app.id,
                InterviewSlot.status.in_(("SCHEDULED", "CONFIRMED")),
            )
        )
        slot_id = linked_slot.id if linked_slot is not None else None

    planned_total = payload.total_questions
    if payload.generation_mode == "BANK_ONLY":
        bank_count = len(
            db.scalars(
                select(InterviewQuestion.id).where(
                    InterviewQuestion.program_id == app.program_id,
                    InterviewQuestion.is_active.is_(True),
                )
            ).all()
        )
        if bank_count == 0:
            raise AppError(
                "Aucune question active n'est configurée dans la banque pour cette formation.",
                status_code=400,
                code="interview_bank_empty",
            )
        planned_total = min(planned_total, bank_count)

    session = InteractiveInterviewSession(
        session_number=f"INT-{datetime.now(timezone.utc).year}-{uuid4().hex[:6].upper()}",
        application_id=app.id,
        candidate_id=actor.id,
        program_id=app.program_id,
        interview_slot_id=slot_id,
        status="IN_PROGRESS",
        language=payload.language,
        generation_mode=payload.generation_mode,
        total_questions=planned_total,
        current_question_order=1,
        answered_questions=0,
    )
    db.add(session)
    db.flush()

    first_turn = await _materialize_next_turn(
        db,
        session=session,
        program=app.program,
        order=1,
        prior_turns=[],
        use_llm=payload.use_llm,
    )
    db.add(first_turn)
    db.commit()

    loaded = _load_session(db, session.id)
    turns_out = [_serialize_turn(t, include_expected_answers=False) for t in loaded.turns]
    return InteractiveInterviewDetailOut(
        session=_serialize_session(loaded),
        resumed=False,
        current_question=turns_out[0] if turns_out else None,
        turns=turns_out,
    )


async def submit_interactive_answer(
    db: Session,
    session_id: int,
    actor: User,
    payload: InteractiveAnswerRequest,
) -> InteractiveAnswerResponse:
    session = _load_session(db, session_id)
    if session is None:
        raise AppError("Session d'entretien introuvable.", status_code=404, code="interview_session_not_found")
    if session.candidate_id != actor.id:
        raise AppError("Accès refusé à cette session d'entretien.", status_code=403, code="forbidden")
    if session.status != "IN_PROGRESS":
        raise AppError(
            "Cet entretien interactif est déjà terminé ou annulé.",
            status_code=409,
            code="interview_session_not_active",
        )

    pending_turn = next((t for t in session.turns if t.answer_status == "ASKED"), None)
    if pending_turn is None:
        raise AppError(
            "Aucune question en attente de réponse dans cette session.",
            status_code=409,
            code="no_pending_question",
        )

    now = datetime.now(timezone.utc)
    if payload.skip:
        pending_turn.candidate_answer = None
        pending_turn.answer_status = "SKIPPED"
    else:
        pending_turn.candidate_answer = payload.answer_text
        pending_turn.answer_status = "ANSWERED"
    pending_turn.answered_at = now
    session.answered_questions = sum(1 for t in session.turns if t.answer_status in {"ANSWERED", "SKIPPED"})

    next_turn_obj: Optional[InterviewSessionTurn] = None
    completed = False

    if session.answered_questions >= session.total_questions:
        session.status = "COMPLETED"
        session.completed_at = now
        completed = True
    else:
        next_order = pending_turn.question_order + 1
        next_turn_obj = await _materialize_next_turn(
            db,
            session=session,
            program=session.program,
            order=next_order,
            prior_turns=list(session.turns),
            use_llm=payload.use_llm,
        )
        session.current_question_order = next_order
        db.add(next_turn_obj)

    db.commit()
    loaded = _load_session(db, session.id)
    saved_loaded = next(t for t in loaded.turns if t.id == pending_turn.id)
    next_loaded = (
        next((t for t in loaded.turns if t.question_order == loaded.current_question_order and t.answer_status == "ASKED"), None)
        if not completed
        else None
    )

    return InteractiveAnswerResponse(
        session=_serialize_session(loaded),
        saved_turn=_serialize_turn(saved_loaded, include_expected_answers=False),
        next_question=_serialize_turn(next_loaded, include_expected_answers=False) if next_loaded else None,
        completed=completed,
    )


def _ensure_session_view_access(session: InteractiveInterviewSession, actor: User) -> bool:
    """Return True if actor can see expected reference answers (staff), raise 403 otherwise."""
    if actor.role == "CANDIDAT":
        if session.candidate_id != actor.id:
            raise AppError("Accès refusé à cette session d'entretien.", status_code=403, code="forbidden")
        return False
    if actor.role == "RESPONSABLE":
        if session.program is None or actor.institution_id != session.program.institution_id:
            raise AppError(
                "Accès refusé : cette session appartient à une autre institution.",
                status_code=403,
                code="forbidden_institution",
            )
        return True
    if actor.role == "ADMINISTRATEUR":
        return True
    raise AppError("Accès refusé.", status_code=403, code="forbidden")


def get_interactive_interview_detail(
    db: Session,
    session_id: int,
    actor: User,
) -> InteractiveInterviewDetailOut:
    session = _load_session(db, session_id)
    if session is None:
        raise AppError("Session d'entretien introuvable.", status_code=404, code="interview_session_not_found")
    can_see_expected = _ensure_session_view_access(session, actor)

    turns_out = [_serialize_turn(t, include_expected_answers=can_see_expected) for t in session.turns]
    current_q = (
        next((t for t in turns_out if t.answer_status == "ASKED"), None)
        if session.status == "IN_PROGRESS"
        else None
    )
    return InteractiveInterviewDetailOut(
        session=_serialize_session(session),
        resumed=session.status == "IN_PROGRESS",
        current_question=current_q,
        turns=turns_out,
    )


def list_my_interactive_interviews(
    db: Session,
    candidate: User,
) -> List[InteractiveInterviewSessionSummaryOut]:
    rows = db.scalars(
        select(InteractiveInterviewSession)
        .options(
            selectinload(InteractiveInterviewSession.application),
            selectinload(InteractiveInterviewSession.program),
        )
        .where(InteractiveInterviewSession.candidate_id == candidate.id)
        .order_by(InteractiveInterviewSession.started_at.desc(), InteractiveInterviewSession.id.desc())
    ).all()
    return [_serialize_session(s) for s in rows]


def list_interactive_interviews_for_review(
    db: Session,
    actor: User,
    *,
    application_id: Optional[int] = None,
    status_filter: Optional[str] = None,
) -> List[InteractiveInterviewSessionSummaryOut]:
    if actor.role not in _MANAGER_ROLES:
        raise AppError("Accès réservé aux responsables et administrateurs.", status_code=403, code="forbidden")
    stmt = (
        select(InteractiveInterviewSession)
        .join(InteractiveInterviewSession.program)
        .options(
            selectinload(InteractiveInterviewSession.application),
            selectinload(InteractiveInterviewSession.program),
        )
    )
    if actor.role == "RESPONSABLE":
        stmt = stmt.where(Program.institution_id == actor.institution_id)
    if application_id is not None:
        stmt = stmt.where(InteractiveInterviewSession.application_id == application_id)
    if status_filter:
        clean_status = status_filter.strip().upper()
        if clean_status not in SESSION_STATUS_LABELS:
            raise AppError("Statut de session invalide.", status_code=400, code="invalid_status")
        stmt = stmt.where(InteractiveInterviewSession.status == clean_status)
    rows = db.scalars(
        stmt.order_by(InteractiveInterviewSession.started_at.desc(), InteractiveInterviewSession.id.desc())
    ).all()
    return [_serialize_session(s) for s in rows]


def cancel_interactive_interview(
    db: Session,
    session_id: int,
    actor: User,
) -> InteractiveInterviewSessionSummaryOut:
    session = _load_session(db, session_id)
    if session is None:
        raise AppError("Session d'entretien introuvable.", status_code=404, code="interview_session_not_found")
    _ensure_session_view_access(session, actor)

    if session.status != "IN_PROGRESS":
        raise AppError(
            "Seul un entretien en cours peut être annulé.",
            status_code=409,
            code="interview_session_not_active",
        )
    session.status = "CANCELLED"
    session.completed_at = datetime.now(timezone.utc)
    db.commit()
    loaded = _load_session(db, session.id)
    return _serialize_session(loaded)
