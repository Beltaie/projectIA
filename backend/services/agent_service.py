"""Orchestrateur de l'agent IA (SA-61/SA-62/SA-76) : intention, mémoire multi-tours, outils, confirmation.

Architecture hybride (voir docs/AGENT_ARCHITECTURE_DECISION.md) :
  1. Normalisation (arabizi/derja, accents) puis routage déterministe par mots entiers.
  2. Mémoire de conversation : le profil candidat partiel, les données de démarche
     (préinscription / rendez-vous) et l'attente sont conservés entre les tours
     (table agent_conversation_states).
  3. Repli LLM optionnel (use_llm) : choisit UN outil en lecture seule parmi ceux activés.
     Le LLM ne peut jamais déclencher une opération qui modifie des données.
  4. Garde-fous (SA-63) avant chaque outil, récapitulatif et confirmation explicite
     avant toute opération mutante (pre_register, book_interview).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.agent import AgentConversationState
from models.catalog import Institution
from models.interview_session import InteractiveInterviewSession
from models.user import CandidateProfile, User
from schemas.agent import (
    AgentAskRequest,
    AgentAskResponse,
    AgentSourceCitation,
    AgentToolCallTrace,
    CandidateProfileInput,
)
from schemas.interview_session import InteractiveAnswerRequest, InteractiveInterviewStartRequest
from services.agent_config_service import DEFAULT_TOOL_DEFINITIONS, MUTATING_TOOLS, get_tool_config
from services.agent_guard_service import (
    check_tool_access,
    check_tool_permission_and_rate,
    create_pending_confirmation,
)
from services.agent_messages import msg
from services.agent_tools_service import (
    _resolve_programs,
    active_program_codes,
    evaluate_orientation_profile,
    find_program_codes,
    latest_academic_year,
    matches_any,
    merge_profiles,
    normalize_for_matching,
    parse_interview_booking_fields_from_text,
    parse_preregistration_fields_from_text,
    parse_profile_from_text,
    profile_has_hints,
    tool_catalog_conditions,
    tool_catalog_deadlines,
    tool_catalog_fees,
    tool_catalog_programs,
)
from services.answer_service import grounded_answer
from services.application_service import list_my_applications
from services.embedding_service import get_embedding_provider
from services.interactive_interview_service import (
    cancel_interactive_interview,
    start_or_resume_interactive_interview,
    submit_interactive_answer,
)
from services.interview_service import list_interview_slots
from services.language_detect import detect_language
from services.llm_service import get_llm_service
from services.text_normalization import expand_for_retrieval, extract_entities

logger = logging.getLogger(__name__)

AWAITING_ORIENTATION = "orientation_profile"
AWAITING_PREREGISTER = "pre_register"
AWAITING_BOOK_INTERVIEW = "book_interview"
AWAITING_INTERVIEW = "interactive_interview"
_STATE_TTL = timedelta(hours=2)

_ELIGIBLE_APP_STATUSES = {"SUBMITTED", "UNDER_REVIEW", "INTERVIEW_REQUIRED", "WAITLISTED"}

# ---------------------------------------------------------------------------
# Level 1: deterministic router. Patterns apply to normalize_for_matching() output
# (lowercase, no accents, punctuation -> spaces) and always use word boundaries.
# ---------------------------------------------------------------------------

_APPLY_STEM = [
    r"\b(preinscri\w*|inscri\w*|postuler|candidater|apply|register|enrol\w*|nsajel\w*|nsajjel\w*|سجل\w*|التسجيل|تسجيل)\b"
]
_APPLY_DESIRE = [
    r"\b(je veux|je voudrais|j aimerais|je souhaite|i want|i would like|i d like|nheb|n7eb|نحب|اريد|ابغى)\b",
    r"\b(preinscri\w*|inscri\w*)\s+moi\b",
    r"\b(sign me up|register me|enrol me)\b",
]
_HOW_TO = [r"\b(comment|how|procedure|etapes?|demarches?|modalites|كيف|kifash|kifech|kifach)\b"]

_INTERVIEW_NOUN = [r"\b(rendez[\s\-]?vous|rdv|entretien\w*|creneau\w*|slots?|appointments?|interview\w*)\b"]
_BOOK_VERB = [r"\b(reserver|prendre|fixer|planifier|choisir|confirmer|book|schedule|reserve)\b"]
_SLOTS_LIST = [
    r"\b(creneaux?|slots?|disponibilit\w*|horaires?\s+d\s*entretien|voir\s+les\s+(?:rdv|rendez[\s\-]?vous))\b",
    r"\b(creneau\w*|slots?|rendez[\s\-]?vous|entretien\w*)\b.{0,30}\b(disponibles?|available|ouvert\w*)\b",
    r"\b(disponibles?|available|lister?|voir|consulter)\b.{0,30}\b(creneau\w*|slots?|rendez[\s\-]?vous|entretien\w*)\b",
]
_INTERACTIVE_INTERVIEW = [
    r"\b(entretien\s+interactif|interactive\s+interview)\b",
    r"\b(passer|commencer|demarrer|lancer|reprendre|simuler)\b.{0,20}\b(entretien|interview)\b",
    r"\b(start|resume|begin|take)\b.{0,20}\b(interview)\b",
]
_STOP_INTERVIEW = [
    r"\b(arreter|annuler|quitter|interrompre|suspendre|stop|cancel|quit|pause)\b.{0,25}\b(entretien|interview|session)\b",
]
_CANCEL_INTERVIEW = [r"\b(annuler|cancel)\b"]
_SKIP_QUESTION = re.compile(r"^(?:passer|skip|je passe|je ne sais pas)$")
_GREETING = [
    r"\b(bonjour|bonsoir|salut|coucou|hello|hi|hey|marhba|marhaba|asslama|aslama|ahla|salam|مرحبا|اهلا|سلام)\b"
]

_ORIENTATION = [
    r"\borient\w*",
    r"\brecommand\w*",
    r"\bconseil\w*",
    r"\bquelle? (filiere|formation|programme) (choisir|me convient|pour moi)\b",
    r"\b(choisir|choose|pick)\b.{0,30}\b(formation|filiere|programme|program|parcours|studies)\b",
    r"\b(mon profil|my profile)\b",
    r"\bwhat should i study\b",
    r"\bتوجيه\b",
]
_FEES = [
    r"\b(frais|tarifs?|prix|couts?|montants?|tuition|fees?|bourses?|promotions?|combien|scolarite|price|cost|معاليم|مصاريف|9addech|3addech|قداش)\b"
]
_NOT_FEES = [r"\bcombien (de temps|d annees|d ans|de places|d etudiants)\b"]
_CONDITIONS = [
    r"\b(conditions?|prerequis|admission|admissibilite|eligib\w*|requirements?|criteres?|شروط)\b",
    r"\bdiplome (requis|demande|necessaire|exige)\b",
    r"\bquel diplome\b",
    r"\bmoyenne (minimale|minimum|requise)\b",
]
_DEADLINES = [
    r"\b(deadlines?|date limite|dates limites|cloture|calendrier|rentree|derniere date|dernier delai|delais?|اجال|اخر اجل|موعد)\b",
    r"\bquand\b.{0,40}\b(inscri\w*|depot|dossier|candidat\w*|rentree|commence|debut|limite)\b",
    r"\bwhen\b.{0,40}\b(apply|deadline|start|register)\b",
]
_PROGRAMS = [r"\b(programmes?|formations?|filieres?|liste|catalogue|licences?|masters?|cycles?|programs?|courses?|تكوين\w*)\b"]
_RAG = [
    r"\b(reglement\w*|rattrapage|procedures?|brochures?|documents?|campus|stages?|examens?|absences?|logement|foyer"
    r"|transport|bibliotheque|clubs?|discipline|equivalences?|regulations?|internships?|exams?)\b"
]


def _detect_intents(normalized: str, *, has_program: bool) -> List[str]:
    """Return the explicit intents found in the message (may be empty)."""
    intents: List[str] = []

    wants_to_apply = matches_any(_APPLY_STEM, normalized)
    asks_how = matches_any(_HOW_TO, normalized)
    if wants_to_apply and matches_any(_APPLY_DESIRE, normalized) and not asks_how:
        intents.append("pre_register")
    elif wants_to_apply and asks_how:
        # "Comment s'inscrire ?" is a question about the procedure, not an action.
        if has_program:
            intents.append("catalog_conditions")
        intents.append("rag_answer")

    wants_interactive = matches_any(_INTERACTIVE_INTERVIEW, normalized) and not asks_how
    has_interview_noun = matches_any(_INTERVIEW_NOUN, normalized)
    wants_to_book = has_interview_noun and matches_any(_BOOK_VERB, normalized) and not asks_how and not wants_interactive
    wants_slots_list = matches_any(_SLOTS_LIST, normalized) and not wants_to_book and not asks_how and not wants_interactive
    if wants_interactive:
        intents.append("interactive_interview")
    elif wants_to_book:
        intents.append("book_interview")
    elif wants_slots_list:
        intents.append("interview_slots_list")

    if matches_any(_ORIENTATION, normalized):
        intents.append("orientation_recommend")
    if matches_any(_FEES, normalized) and not matches_any(_NOT_FEES, normalized):
        intents.append("catalog_fees")
    if matches_any(_CONDITIONS, normalized) and "catalog_conditions" not in intents:
        intents.append("catalog_conditions")
    if matches_any(_DEADLINES, normalized):
        intents.append("catalog_deadlines")
    if not intents and matches_any(_PROGRAMS, normalized):
        intents.append("catalog_programs")
    if matches_any(_RAG, normalized) and "rag_answer" not in intents:
        intents.append("rag_answer")
    return intents


# ---------------------------------------------------------------------------
# Level 2: optional LLM router (read-only tools only)
# ---------------------------------------------------------------------------


async def _maybe_llm_route(db: Session, query: str, *, actor_role: str, is_authenticated: bool) -> Optional[str]:
    """Ask the local LLM to pick ONE read-only tool among those currently allowed for this user."""
    options: List[Tuple[str, str]] = []
    for definition in DEFAULT_TOOL_DEFINITIONS:
        name = str(definition["tool_name"])
        if name in MUTATING_TOOLS or name == "interactive_interview":
            continue  # an LLM guess must never trigger a data modification or interactive session
        cfg = get_tool_config(db, name)
        if check_tool_access(cfg, actor_role=actor_role, is_authenticated=is_authenticated) is None:
            options.append((name, cfg.description))
    if not options:
        return None

    tool_list = "\n".join(f"- {name} : {description}" for name, description in options)
    prompt = (
        "Tu es le routeur d'un assistant d'admission universitaire. "
        "Choisis UN seul outil pour répondre à la question.\n"
        f"Outils disponibles :\n{tool_list}\n"
        f"Question : {query}\n"
        "Réponds uniquement par le nom exact de l'outil."
    )
    try:
        res = await get_llm_service().generate_chat_reply(prompt, language="fr", history=None)
        reply = (res.get("answer") or "").strip().lower()
        for name, _ in options:
            if re.search(rf"\b{re.escape(name)}\b", reply):
                return name
    except Exception as exc:  # LLM unavailable: deterministic fallback stays in place
        logger.debug("LLM fallback routing skipped: %s", exc)
    return None


# ---------------------------------------------------------------------------
# Conversation memory (SA-66 / SA-76)
# ---------------------------------------------------------------------------


def _load_state(
    db: Session,
    memory_key: Optional[str],
) -> Tuple[CandidateProfileInput, Dict[str, Any], Optional[str]]:
    if not memory_key:
        return CandidateProfileInput(), {}, None
    row = db.get(AgentConversationState, memory_key)
    if row is None:
        return CandidateProfileInput(), {}, None
    updated = row.updated_at
    if updated is not None and updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    if updated is not None and datetime.now(timezone.utc) - updated > _STATE_TTL:
        return CandidateProfileInput(), {}, None
    try:
        profile = CandidateProfileInput(**json.loads(row.profile_json or "{}"))
    except (ValueError, TypeError):
        profile = CandidateProfileInput()
    try:
        workflow = json.loads(getattr(row, "workflow_json", "{}") or "{}")
        if not isinstance(workflow, dict):
            workflow = {}
    except (ValueError, TypeError):
        workflow = {}
    return profile, workflow, row.awaiting


def _save_state(
    db: Session,
    memory_key: Optional[str],
    profile: CandidateProfileInput,
    workflow_data: Dict[str, Any],
    awaiting: Optional[str],
) -> None:
    if not memory_key:
        return
    row = db.get(AgentConversationState, memory_key)
    if row is None:
        row = AgentConversationState(session_key=memory_key)
        db.add(row)
    row.profile_json = profile.model_dump_json(exclude_none=True)
    row.workflow_json = json.dumps(workflow_data, ensure_ascii=False)
    row.awaiting = awaiting
    row.updated_at = datetime.now(timezone.utc)
    db.commit()


def _default_academic_year(today: Optional[datetime] = None) -> str:
    """Upcoming intake: from September on, applications target next year's intake."""
    today = today or datetime.now(timezone.utc)
    start = today.year + 1 if today.month >= 9 else today.year
    return f"{start}/{start + 1}"


def _pick_intake_academic_year(
    query: str,
    years: Optional[List[str]],
    bac_year: Optional[Any],
) -> Optional[str]:
    """Select an intake academic year while avoiding confusing bac_year (e.g. 'bac 2024') with the intake."""
    if not years:
        return None
    bac_str = str(bac_year) if bac_year is not None else None
    lower = query.lower()
    for y in years:
        if "/" in y:
            return y
        if y != bac_str or re.search(
            rf"\b(?:pour|rentr[eé]e|session|ann[eé]e\s+universitaire|admission|candidature)\s+(?:en\s+|de\s+)?{re.escape(y)}\b",
            lower,
        ):
            return f"{y}/{int(y) + 1}"
    return None


def _format_prereg_field_labels(fields: List[str], language: str) -> str:
    labels_fr = {
        "phone": "téléphone",
        "bac_type": "type/section de baccalauréat",
        "bac_year": "année du bac",
        "bac_average": "moyenne (/20)",
        "current_level": "niveau actuel",
    }
    labels_en = {
        "phone": "phone number",
        "bac_type": "baccalaureate/diploma type",
        "bac_year": "baccalaureate year",
        "bac_average": "average grade (/20)",
        "current_level": "current academic level",
    }
    labels_ar = {
        "phone": "رقم الهاتف",
        "bac_type": "نوع الباكالوريا/الشهادة",
        "bac_year": "سنة الباكالوريا",
        "bac_average": "المعدل (/20)",
        "current_level": "المستوى الحالي",
    }
    table = labels_en if language in {"en", "zh"} else (labels_ar if language == "ar" else labels_fr)
    return ", ".join(table.get(f, f) for f in fields)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


async def orchestrate_agent_turn(
    db: Session,
    *,
    req: AgentAskRequest,
    actor_role: str,
    actor_user: Optional[User],
    session_key: str,
    memory_key: Optional[str] = None,
) -> AgentAskResponse:
    """One agent turn: normalize -> recall -> route -> guard -> tool call -> localized answer."""
    language = detect_language(req.query)
    expanded = expand_for_retrieval(req.query)
    entities = extract_entities(req.query)
    normalized = normalize_for_matching(f"{req.query} {expanded}")
    is_authenticated = actor_user is not None

    program_codes = find_program_codes(db, req.query, entities.get("programs")) or None
    institution_codes = entities.get("institutions") or None
    years = entities.get("years") or None

    stored_profile, stored_workflow, awaiting = _load_state(db, memory_key)
    message_profile = parse_profile_from_text(req.query)
    profile = merge_profiles(stored_profile, message_profile, req.profile)

    prereg_parsed = parse_preregistration_fields_from_text(req.query)
    booking_parsed = parse_interview_booking_fields_from_text(
        req.query,
        allow_bare_number=(awaiting == AWAITING_BOOK_INTERVIEW),
    )

    active_int_session: Optional[InteractiveInterviewSession] = None
    interview_action = "start"
    int_state_init = dict(stored_workflow.get("interactive_interview") or {})
    if awaiting == AWAITING_INTERVIEW and int_state_init.get("session_id"):
        candidate_db_session = db.get(InteractiveInterviewSession, int(int_state_init["session_id"]))
        if candidate_db_session is not None and candidate_db_session.status == "IN_PROGRESS":
            active_int_session = candidate_db_session

    if active_int_session is not None:
        if matches_any(_STOP_INTERVIEW, normalized):
            intents = ["interactive_interview"]
            interview_action = "stop"
        elif matches_any(_INTERACTIVE_INTERVIEW, normalized):
            intents = ["interactive_interview"]
            interview_action = "resume"
        else:
            intents = ["interactive_interview"]
            interview_action = "answer"
    else:
        intents = _detect_intents(normalized, has_program=bool(program_codes))
        if intents == ["catalog_programs"] and not matches_any([r"\b(liste|catalogue|quels sont|quelles sont)\b"], normalized):
            if awaiting == AWAITING_PREREGISTER and (program_codes or prereg_parsed):
                intents = ["pre_register"]
            elif awaiting == AWAITING_BOOK_INTERVIEW and (booking_parsed or program_codes):
                intents = ["book_interview"]
            elif awaiting == AWAITING_INTERVIEW and (booking_parsed or program_codes):
                intents = ["interactive_interview"]

        if not intents:
            answering_prereg = awaiting == AWAITING_PREREGISTER and (
                bool(program_codes) or bool(years) or bool(prereg_parsed) or req.profile is not None
            )
            answering_booking = awaiting == AWAITING_BOOK_INTERVIEW and (
                bool(booking_parsed) or bool(program_codes)
            )
            answering_interview_app = awaiting == AWAITING_INTERVIEW and (
                bool(booking_parsed) or bool(program_codes)
            )
            answering_orientation = awaiting == AWAITING_ORIENTATION and profile_has_hints(message_profile)
            describes_profile = sum(
                getattr(message_profile, f) is not None for f in ("diplome", "domaine", "objectifs", "moyenne")
            ) >= 2

            if answering_prereg:
                intents.append("pre_register")
            elif answering_booking:
                intents.append("book_interview")
            elif answering_interview_app:
                intents.append("interactive_interview")
            elif req.profile is not None or answering_orientation or describes_profile:
                intents.append("orientation_recommend")

        if not intents and not program_codes and not institution_codes:
            if len(normalized.split()) <= 5 and matches_any(_GREETING, normalized):
                intents = ["greeting"]

        if not intents:
            if req.use_llm:
                llm_choice = await _maybe_llm_route(
                    db, req.query, actor_role=actor_role, is_authenticated=is_authenticated
                )
                if llm_choice:
                    intents = [llm_choice]
        if not intents:
            intents = ["catalog_programs"] if (program_codes or institution_codes) else ["rag_answer"]

    tool_traces: List[AgentToolCallTrace] = []
    citations: List[AgentSourceCitation] = []
    answer_parts: List[str] = []
    recommendations: List[Dict[str, Any]] = []
    available_slots_out: List[Dict[str, Any]] = []
    workflow_summary: Optional[Dict[str, Any]] = None
    interview_session_out: Optional[Dict[str, Any]] = None
    needs_clarification = False
    missing_fields: List[str] = []
    pending_conf = None
    refused = False
    profile_used = False
    workflow_used = False
    next_awaiting: Optional[str] = None
    workflow_data = dict(stored_workflow)

    for tool_name in intents:
        if tool_name == "greeting":
            answer_parts.append(msg(language, "greeting_welcome"))
            continue

        sig_extra = (
            f"int:{active_int_session.id}:q{active_int_session.current_question_order}:{interview_action}"
            if tool_name == "interactive_interview" and active_int_session is not None
            else f"{program_codes}|{institution_codes}"
        )
        allowed, guard_status, reason = check_tool_permission_and_rate(
            db,
            tool_name=tool_name,
            actor_role=actor_role,
            is_authenticated=is_authenticated,
            session_key=session_key,
            args_signature=f"{req.query}|{sig_extra}",
        )
        if not allowed:
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, status=guard_status, details=reason))
            answer_parts.append(msg(language, f"guard_{reason}"))
            refused = True
            continue

        if tool_name == "catalog_programs":
            data = tool_catalog_programs(
                db, program_codes=program_codes, institution_codes=institution_codes, institution_id=req.institution_id
            )
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_CATALOG", status="executed"))
            progs = data["programs"]
            if not progs:
                answer_parts.append(msg(language, "no_programs"))
            else:
                lines = [msg(language, "programs_header")]
                for p in progs[:6]:
                    lines.append(
                        f"- {p['name_fr']} ({p['code']}, {p['institution_code']}) — {p['track']}, "
                        f"{msg(language, 'language_label')} : {p['language']}"
                    )
                    citations.append(
                        AgentSourceCitation(source_type="POSTGRES_CATALOG", label=f"Catalogue {p['institution_code']} — {p['code']}")
                    )
                answer_parts.append("\n".join(lines))

        elif tool_name == "catalog_fees":
            data = tool_catalog_fees(
                db,
                program_codes=program_codes,
                institution_codes=institution_codes,
                institution_id=req.institution_id,
                years=years,
            )
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_CATALOG", status="executed"))
            fees = data["fees"]
            if not fees:
                answer_parts.append(msg(language, "no_fees"))
            else:
                lines = [msg(language, "fees_header")]
                for f in fees[:6]:
                    promo_txt = ""
                    if f["promotions"]:
                        promo_txt = f" | {msg(language, 'promotions_label')} : " + ", ".join(pr["title"] for pr in f["promotions"])
                    lines.append(
                        f"- {f['program_name']} ({f['program_code']}, {f['institution_code']}) — "
                        f"{f['fee_type']} {f['academic_year']} : {f['amount']:.0f} {f['currency']}{promo_txt}"
                    )
                    citations.append(
                        AgentSourceCitation(
                            source_type="POSTGRES_CATALOG",
                            label=f"Tarifs {f['program_code']} ({f['academic_year']})",
                            details=f.get("source"),
                        )
                    )
                answer_parts.append("\n".join(lines))

        elif tool_name == "catalog_conditions":
            data = tool_catalog_conditions(
                db, program_codes=program_codes, institution_codes=institution_codes, institution_id=req.institution_id
            )
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_CATALOG", status="executed"))
            conds = data["conditions"]
            if not conds:
                answer_parts.append(msg(language, "no_conditions"))
            else:
                lines = [msg(language, "conditions_header")]
                for c in conds[:6]:
                    dip_txt = f"{msg(language, 'required_diploma_label')} : {c['required_diploma']} — " if c["required_diploma"] else ""
                    lines.append(f"- {c['program_name']} ({c['program_code']}, {c['institution_code']}) — {dip_txt}{c['condition_fr']}")
                    citations.append(
                        AgentSourceCitation(
                            source_type="POSTGRES_CATALOG",
                            label=f"Conditions d'admission {c['program_code']} ({c['academic_year']})",
                            details=c.get("source"),
                        )
                    )
                answer_parts.append("\n".join(lines))

        elif tool_name == "catalog_deadlines":
            data = tool_catalog_deadlines(
                db, program_codes=program_codes, institution_codes=institution_codes, institution_id=req.institution_id
            )
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_CATALOG", status="executed"))
            dls = data["deadlines"]
            if not dls:
                answer_parts.append(msg(language, "no_deadlines"))
            else:
                lines = [msg(language, "deadlines_header")]
                for d in dls[:6]:
                    lines.append(f"- {d['program_code']} ({d['institution_code']}, {d['deadline_type']}) : {d['deadline_date']}")
                    citations.append(
                        AgentSourceCitation(
                            source_type="POSTGRES_CATALOG",
                            label=f"Calendrier {d['program_code']} ({d['deadline_type']})",
                            details=d.get("source"),
                        )
                    )
                answer_parts.append("\n".join(lines))

        elif tool_name == "orientation_recommend":
            profile_used = True
            orient = evaluate_orientation_profile(db, profile, language)
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_CATALOG", status="executed"))
            if orient["needs_clarification"]:
                needs_clarification = True
                missing_fields = orient["missing_fields"]
                next_awaiting = AWAITING_ORIENTATION
                answer_parts.append(orient["question"])
            else:
                recommendations = orient["recommendations"]
                if not recommendations:
                    answer_parts.append(msg(language, "no_recommendations"))
                else:
                    lines = [msg(language, "orientation_header")]
                    for idx, rec in enumerate(recommendations, start=1):
                        fee_txt = (
                            msg(language, "fee_per_year", amount=f"{rec['annual_fee_tnd']:.0f}")
                            if rec["annual_fee_tnd"] is not None
                            else msg(language, "fee_not_published")
                        )
                        reasons_txt = "; ".join(rec["reasons"]) if rec["reasons"] else msg(language, "profile_compatible")
                        warn_txt = f" | {msg(language, 'warning_label')} : {'; '.join(rec['warnings'])}" if rec["warnings"] else ""
                        eligible_txt = "" if rec["eligible"] else f" [{msg(language, 'not_eligible_label')}]"
                        lines.append(
                            f"{idx}. {rec['program_name']} ({rec['program_code']}, {rec['institution_code']}, "
                            f"{rec['language']}, {fee_txt}){eligible_txt} — {reasons_txt}{warn_txt}"
                        )
                        citations.append(
                            AgentSourceCitation(
                                source_type="POSTGRES_CATALOG",
                                label=f"Orientation {rec['program_code']} ({rec['institution_code']})",
                            )
                        )
                    answer_parts.append("\n".join(lines))

        elif tool_name == "pre_register":
            workflow_used = True
            db_profile = db.scalar(select(CandidateProfile).where(CandidateProfile.user_id == actor_user.id))
            prereg_state = dict(workflow_data.get("pre_register", {}))

            # 1. Existing DB defaults (lowest priority)
            db_defaults: Dict[str, Any] = {}
            if actor_user.phone:
                db_defaults["phone"] = actor_user.phone
            if db_profile is not None:
                for col in ("bac_type", "bac_year", "bac_average", "current_level", "target_campus", "career_objective"):
                    val = getattr(db_profile, col)
                    if val is not None:
                        db_defaults[col] = float(val) if col == "bac_average" else val

            merged_prereg = {**db_defaults, **prereg_state}
            if req.profile is not None:
                if req.profile.diplome:
                    merged_prereg["bac_type"] = req.profile.diplome
                if req.profile.moyenne is not None:
                    merged_prereg["bac_average"] = req.profile.moyenne
                if req.profile.niveau:
                    merged_prereg["current_level"] = req.profile.niveau
                if req.profile.objectifs:
                    merged_prereg["career_objective"] = req.profile.objectifs
                if req.profile.institution_code:
                    merged_prereg["target_campus"] = req.profile.institution_code

            merged_prereg.update(prereg_parsed)
            if program_codes:
                merged_prereg["program_code"] = program_codes[0]
            intake_year = _pick_intake_academic_year(req.query, years, prereg_parsed.get("bac_year"))
            if intake_year:
                merged_prereg["academic_year"] = intake_year

            workflow_data["pre_register"] = merged_prereg

            resolved_code = merged_prereg.get("program_code")
            programs = _resolve_programs(db, program_codes=[resolved_code]) if resolved_code else []
            target_program = programs[0] if programs else None

            missing_mandatory = [
                f for f in ("phone", "bac_type", "bac_year", "bac_average", "current_level")
                if merged_prereg.get(f) in (None, "")
            ]

            if target_program is None:
                tool_traces.append(
                    AgentToolCallTrace(
                        tool_name=tool_name,
                        source_type="POSTGRES_APPLICATIONS",
                        status="needs_confirmation",
                        details="program_missing",
                    )
                )
                needs_clarification = True
                missing_fields = ["program_code", *missing_mandatory]
                next_awaiting = AWAITING_PREREGISTER
                workflow_summary = {
                    "tool_name": "pre_register",
                    "missing_fields": missing_fields,
                    **merged_prereg,
                }
                answer_parts.append(
                    msg(language, "prereg_need_program", codes=", ".join(active_program_codes(db)[:8]))
                )
            else:
                academic_year = merged_prereg.get("academic_year") or latest_academic_year(target_program) or _default_academic_year()
                merged_prereg["academic_year"] = academic_year
                save_as_draft = bool(merged_prereg.get("save_as_draft", False))

                bac_parts = []
                if merged_prereg.get("bac_type"):
                    bac_parts.append(str(merged_prereg["bac_type"]))
                if merged_prereg.get("bac_year"):
                    bac_parts.append(f"({merged_prereg['bac_year']})")
                if merged_prereg.get("bac_average") is not None:
                    bac_parts.append(f"— {merged_prereg['bac_average']}/20")
                bac_info = " ".join(bac_parts) if bac_parts else "—"

                recap_text = msg(
                    language,
                    "prereg_recap",
                    candidate_name=f"{actor_user.first_name} {actor_user.last_name}".strip(),
                    program_name=target_program.name_fr,
                    program_code=target_program.code,
                    academic_year=academic_year,
                    phone=merged_prereg.get("phone") or "—",
                    bac_info=bac_info,
                    level=merged_prereg.get("current_level") or "—",
                    target_mode="Brouillon (DRAFT)" if save_as_draft else "Soumission (SUBMITTED)",
                )
                conf_payload = {
                    "program_id": target_program.id,
                    "academic_year": academic_year,
                    **{
                        k: merged_prereg[k]
                        for k in (
                            "phone",
                            "bac_type",
                            "bac_year",
                            "bac_average",
                            "current_level",
                            "target_campus",
                            "career_objective",
                            "motivation_text",
                            "save_as_draft",
                        )
                        if merged_prereg.get(k) not in (None, "")
                    },
                }
                pending_conf = create_pending_confirmation(
                    db,
                    session_key=session_key,
                    user_id=actor_user.id,
                    tool_name="pre_register",
                    payload=conf_payload,
                    summary=recap_text,
                )
                next_awaiting = AWAITING_PREREGISTER
                missing_fields = missing_mandatory
                workflow_summary = {
                    "tool_name": "pre_register",
                    "program_id": target_program.id,
                    "program_code": target_program.code,
                    "program_name": target_program.name_fr,
                    "academic_year": academic_year,
                    "missing_fields": missing_mandatory,
                    **{k: merged_prereg.get(k) for k in ("phone", "bac_type", "bac_year", "bac_average", "current_level", "save_as_draft")},
                }
                tool_traces.append(
                    AgentToolCallTrace(
                        tool_name=tool_name,
                        source_type="POSTGRES_APPLICATIONS",
                        status="needs_confirmation",
                        details="explicit_confirmation_required",
                    )
                )
                citations.append(
                    AgentSourceCitation(
                        source_type="POSTGRES_CATALOG",
                        label=f"Formation {target_program.code} ({target_program.institution.code})",
                    )
                )
                prepared_msg = msg(language, "prereg_prepared", summary=recap_text)
                if missing_mandatory:
                    prepared_msg = (
                        f"{prepared_msg}\n"
                        + msg(
                            language,
                            "prereg_missing_hint",
                            fields=_format_prereg_field_labels(missing_mandatory, language),
                        )
                    )
                answer_parts.append(prepared_msg)

        elif tool_name == "interview_slots_list":
            prog_id_filter: Optional[int] = None
            if program_codes:
                progs = _resolve_programs(db, program_codes=program_codes[:1])
                if progs:
                    prog_id_filter = progs[0].id
            inst_id_filter = req.institution_id
            if inst_id_filter is None and institution_codes:
                inst_obj = db.scalar(select(Institution).where(Institution.code == institution_codes[0].upper()))
                if inst_obj is not None:
                    inst_id_filter = inst_obj.id

            slots = list_interview_slots(
                db,
                actor_user,
                institution_id=inst_id_filter,
                program_id=prog_id_filter,
                modality=booking_parsed.get("modality"),
                available_only=True,
            )
            tool_traces.append(
                AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_INTERVIEWS", status="executed")
            )
            available_slots_out = [s.model_dump(mode="json") for s in slots[:10]]
            if not slots:
                answer_parts.append(msg(language, "no_slots"))
            else:
                lines = [msg(language, "slots_header")]
                for s in slots[:8]:
                    loc = f" — {s.location_or_link}" if s.location_or_link else ""
                    inst_label = f"{s.institution_code}, " if s.institution_code else ""
                    lines.append(
                        f"- Créneau #{s.id} : {s.scheduled_at.strftime('%Y-%m-%d %H:%M UTC')} "
                        f"({inst_label}{s.duration_minutes} min, {s.modality}){loc}"
                    )
                citations.append(
                    AgentSourceCitation(source_type="POSTGRES_INTERVIEWS", label="Créneaux d'entretien disponibles")
                )
                answer_parts.append("\n".join(lines))

        elif tool_name == "book_interview":
            workflow_used = True
            booking_state = dict(workflow_data.get("book_interview", {}))
            booking_state.update(booking_parsed)
            if program_codes:
                booking_state["program_code"] = program_codes[0]
            workflow_data["book_interview"] = booking_state

            all_apps = list_my_applications(db, actor_user)
            eligible_apps = [a for a in all_apps if a.status in _ELIGIBLE_APP_STATUSES]

            target_app = None
            if booking_state.get("application_id"):
                target_app = next((a for a in eligible_apps if a.id == int(booking_state["application_id"])), None)
            elif booking_state.get("application_number"):
                app_num = str(booking_state["application_number"]).upper()
                target_app = next((a for a in eligible_apps if a.application_number == app_num), None)
            elif booking_state.get("program_code"):
                pcode = str(booking_state["program_code"]).upper()
                matching = [a for a in eligible_apps if a.program.code.upper() == pcode]
                if len(matching) == 1:
                    target_app = matching[0]
            elif len(eligible_apps) == 1:
                target_app = eligible_apps[0]

            if target_app is None:
                needs_clarification = True
                missing_fields = ["application_id"]
                next_awaiting = AWAITING_BOOK_INTERVIEW
                tool_traces.append(
                    AgentToolCallTrace(
                        tool_name=tool_name,
                        source_type="POSTGRES_INTERVIEWS",
                        status="needs_confirmation",
                        details="application_missing",
                    )
                )
                if not eligible_apps:
                    answer_parts.append(msg(language, "book_need_application"))
                else:
                    app_labels = ", ".join(f"{a.application_number} ({a.program.code})" for a in eligible_apps[:6])
                    answer_parts.append(msg(language, "book_choose_application", apps=app_labels))
            else:
                booking_state["application_id"] = target_app.id
                booking_state["application_number"] = target_app.application_number

                slots = list_interview_slots(
                    db,
                    actor_user,
                    program_id=target_app.program_id,
                    modality=booking_state.get("modality"),
                    available_only=True,
                )
                available_slots_out = [s.model_dump(mode="json") for s in slots[:10]]
                requested_slot_id = booking_state.get("slot_id")
                chosen_slot = (
                    next((s for s in slots if s.id == int(requested_slot_id)), None)
                    if requested_slot_id is not None
                    else None
                )

                if chosen_slot is None:
                    booking_state.pop("slot_id", None)
                    needs_clarification = True
                    missing_fields = ["slot_id"]
                    next_awaiting = AWAITING_BOOK_INTERVIEW
                    tool_traces.append(
                        AgentToolCallTrace(
                            tool_name=tool_name,
                            source_type="POSTGRES_INTERVIEWS",
                            status="needs_confirmation",
                            details="slot_unavailable" if requested_slot_id is not None else "slot_missing",
                        )
                    )
                    lines = []
                    if requested_slot_id is not None:
                        lines.append(msg(language, "book_slot_unavailable", slot_id=requested_slot_id))
                    if not slots:
                        lines.append(msg(language, "no_slots"))
                        next_awaiting = None
                    else:
                        lines.append(msg(language, "slots_header"))
                        for s in slots[:8]:
                            lines.append(
                                f"- Créneau #{s.id} : {s.scheduled_at.strftime('%Y-%m-%d %H:%M UTC')} "
                                f"({s.duration_minutes} min, {s.modality})"
                            )
                        lines.append(msg(language, "book_choose_slot"))
                        citations.append(
                            AgentSourceCitation(
                                source_type="POSTGRES_INTERVIEWS",
                                label="Créneaux d'entretien disponibles",
                            )
                        )
                    workflow_summary = {
                        "tool_name": "book_interview",
                        "application_id": target_app.id,
                        "application_number": target_app.application_number,
                        "program_code": target_app.program.code,
                        "missing_fields": ["slot_id"],
                    }
                    answer_parts.append("\n".join(lines))
                else:
                    loc_str = f" — {chosen_slot.location_or_link}" if chosen_slot.location_or_link else ""
                    recap_text = msg(
                        language,
                        "book_summary",
                        application_number=target_app.application_number,
                        program_name=target_app.program.name_fr,
                        slot_id=chosen_slot.id,
                        scheduled_at=chosen_slot.scheduled_at.strftime("%Y-%m-%d %H:%M UTC"),
                        duration=chosen_slot.duration_minutes,
                        modality=chosen_slot.modality,
                        location=loc_str,
                    )
                    pending_conf = create_pending_confirmation(
                        db,
                        session_key=session_key,
                        user_id=actor_user.id,
                        tool_name="book_interview",
                        payload={
                            "slot_id": chosen_slot.id,
                            "application_id": target_app.id,
                        },
                        summary=recap_text,
                    )
                    next_awaiting = AWAITING_BOOK_INTERVIEW
                    workflow_summary = {
                        "tool_name": "book_interview",
                        "application_id": target_app.id,
                        "application_number": target_app.application_number,
                        "program_code": target_app.program.code,
                        "slot_id": chosen_slot.id,
                        "scheduled_at": chosen_slot.scheduled_at.isoformat(),
                        "modality": chosen_slot.modality,
                    }
                    tool_traces.append(
                        AgentToolCallTrace(
                            tool_name=tool_name,
                            source_type="POSTGRES_INTERVIEWS",
                            status="needs_confirmation",
                            details="explicit_confirmation_required",
                        )
                    )
                    citations.append(
                        AgentSourceCitation(
                            source_type="POSTGRES_INTERVIEWS",
                            label=f"Créneau #{chosen_slot.id} ({target_app.program.code})",
                        )
                    )
                    answer_parts.append(msg(language, "book_prepared", summary=recap_text))

        elif tool_name == "interactive_interview":
            workflow_used = True
            int_state = dict(workflow_data.get("interactive_interview") or {})

            if interview_action == "stop" and active_int_session is not None:
                if matches_any(_CANCEL_INTERVIEW, normalized):
                    cancelled_summary = cancel_interactive_interview(db, active_int_session.id, actor_user)
                    workflow_data.pop("interactive_interview", None)
                    next_awaiting = None
                    interview_session_out = cancelled_summary.model_dump(mode="json")
                    tool_traces.append(
                        AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_INTERVIEWS", status="executed")
                    )
                    answer_parts.append(
                        msg(language, "int_cancelled", session_number=cancelled_summary.session_number)
                    )
                else:
                    next_awaiting = None
                    tool_traces.append(
                        AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_INTERVIEWS", status="executed")
                    )
                    answer_parts.append(
                        msg(
                            language,
                            "int_paused",
                            session_number=active_int_session.session_number,
                            answered=active_int_session.answered_questions,
                            total=active_int_session.total_questions,
                        )
                    )
            elif interview_action == "answer" and active_int_session is not None:
                skip_flag = bool(_SKIP_QUESTION.match(normalized))
                ans_res = await submit_interactive_answer(
                    db,
                    active_int_session.id,
                    actor_user,
                    InteractiveAnswerRequest(
                        answer_text=None if skip_flag else req.query,
                        skip=skip_flag,
                        use_llm=req.use_llm,
                    ),
                )
                interview_session_out = ans_res.model_dump(mode="json")
                tool_traces.append(
                    AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_INTERVIEWS", status="executed")
                )
                citations.append(
                    AgentSourceCitation(
                        source_type="POSTGRES_INTERVIEWS",
                        label=f"Entretien interactif {ans_res.session.session_number}",
                    )
                )
                if ans_res.completed:
                    workflow_data.pop("interactive_interview", None)
                    next_awaiting = None
                    workflow_summary = {
                        "tool_name": "interactive_interview",
                        "session_id": ans_res.session.id,
                        "session_number": ans_res.session.session_number,
                        "status": ans_res.session.status,
                        "answered_questions": ans_res.session.answered_questions,
                        "total_questions": ans_res.session.total_questions,
                    }
                    answer_parts.append(
                        msg(
                            language,
                            "int_completed",
                            session_number=ans_res.session.session_number,
                            program_code=ans_res.session.program_code or "",
                            answered=ans_res.session.answered_questions,
                            total=ans_res.session.total_questions,
                        )
                    )
                else:
                    next_awaiting = AWAITING_INTERVIEW
                    nq = ans_res.next_question
                    workflow_summary = {
                        "tool_name": "interactive_interview",
                        "session_id": ans_res.session.id,
                        "session_number": ans_res.session.session_number,
                        "current_question_order": ans_res.session.current_question_order,
                        "answered_questions": ans_res.session.answered_questions,
                        "total_questions": ans_res.session.total_questions,
                    }
                    if nq is not None:
                        answer_parts.append(
                            msg(
                                language,
                                "int_answer_next_question",
                                answered=ans_res.session.answered_questions,
                                total=ans_res.session.total_questions,
                                order=nq.question_order,
                                difficulty_label=nq.difficulty_label,
                                type_label=nq.question_type_label,
                                question_text=nq.question_text,
                            )
                        )
            else:
                all_apps = list_my_applications(db, actor_user)
                eligible_apps = [a for a in all_apps if a.status in _ELIGIBLE_APP_STATUSES]

                target_app = None
                if booking_parsed.get("application_id"):
                    target_app = next(
                        (a for a in eligible_apps if a.id == int(booking_parsed["application_id"])), None
                    )
                elif booking_parsed.get("application_number"):
                    app_num = str(booking_parsed["application_number"]).upper()
                    target_app = next((a for a in eligible_apps if a.application_number == app_num), None)
                elif program_codes:
                    pcode = str(program_codes[0]).upper()
                    matching = [a for a in eligible_apps if a.program.code.upper() == pcode]
                    if len(matching) == 1:
                        target_app = matching[0]
                elif int_state.get("application_id"):
                    target_app = next(
                        (a for a in eligible_apps if a.id == int(int_state["application_id"])), None
                    )
                elif len(eligible_apps) == 1:
                    target_app = eligible_apps[0]

                if target_app is None:
                    needs_clarification = True
                    missing_fields = ["application_id"]
                    next_awaiting = AWAITING_INTERVIEW
                    tool_traces.append(
                        AgentToolCallTrace(
                            tool_name=tool_name,
                            source_type="POSTGRES_INTERVIEWS",
                            status="needs_confirmation",
                            details="application_missing",
                        )
                    )
                    if not eligible_apps:
                        answer_parts.append(msg(language, "int_need_application"))
                    else:
                        app_labels = ", ".join(f"{a.application_number} ({a.program.code})" for a in eligible_apps[:6])
                        answer_parts.append(msg(language, "int_choose_application", apps=app_labels))
                else:
                    lang_code = "EN" if language in {"en", "zh"} else ("AR" if language == "ar" else "FR")
                    detail = await start_or_resume_interactive_interview(
                        db,
                        actor_user,
                        InteractiveInterviewStartRequest(
                            application_id=target_app.id,
                            language=lang_code,
                            use_llm=req.use_llm,
                        ),
                    )
                    workflow_data["interactive_interview"] = {
                        "session_id": detail.session.id,
                        "application_id": target_app.id,
                    }
                    interview_session_out = detail.model_dump(mode="json")
                    next_awaiting = AWAITING_INTERVIEW
                    workflow_summary = {
                        "tool_name": "interactive_interview",
                        "session_id": detail.session.id,
                        "session_number": detail.session.session_number,
                        "current_question_order": detail.session.current_question_order,
                        "answered_questions": detail.session.answered_questions,
                        "total_questions": detail.session.total_questions,
                    }
                    tool_traces.append(
                        AgentToolCallTrace(tool_name=tool_name, source_type="POSTGRES_INTERVIEWS", status="executed")
                    )
                    citations.append(
                        AgentSourceCitation(
                            source_type="POSTGRES_INTERVIEWS",
                            label=f"Entretien interactif {detail.session.session_number}",
                        )
                    )
                    cq = detail.current_question
                    if cq is not None:
                        prompt_key = "int_resumed_prompt" if detail.resumed else "int_question_prompt"
                        answer_parts.append(
                            msg(
                                language,
                                prompt_key,
                                session_number=detail.session.session_number,
                                program_code=detail.session.program_code or "",
                                answered=detail.session.answered_questions,
                                total=detail.session.total_questions,
                                order=cq.question_order,
                                difficulty_label=cq.difficulty_label,
                                type_label=cq.question_type_label,
                                question_text=cq.question_text,
                            )
                        )

        elif tool_name == "rag_answer":
            rag_res = grounded_answer(db, req.query, get_embedding_provider(), k=3, institution_id=req.institution_id)
            tool_traces.append(AgentToolCallTrace(tool_name=tool_name, source_type="RAG_CORPUS", status="executed"))
            if rag_res.refused and not answer_parts:
                refused = True
            answer_parts.append(rag_res.answer)
            for c in rag_res.citations:
                page_txt = f"p. {c.page_number}" if c.page_number is not None else None
                citations.append(
                    AgentSourceCitation(
                        source_type="RAG_CORPUS",
                        label=f"{c.document_title} — {c.institution_code}",
                        details=page_txt,
                    )
                )

    if profile_used or workflow_used:
        _save_state(db, memory_key, profile, workflow_data, next_awaiting)

    return AgentAskResponse(
        answer="\n\n".join(part for part in answer_parts if part),
        intent=intents[0],
        language=language,
        refused=refused,
        needs_clarification=needs_clarification,
        missing_profile_fields=missing_fields,
        tool_calls=tool_traces,
        citations=citations,
        pending_confirmation=pending_conf,
        recommendations=recommendations,
        available_slots=available_slots_out,
        workflow_summary=workflow_summary,
        interview_session=interview_session_out,
        profile=profile if profile_used else None,
    )
