"""Orchestrateur de l'agent IA (SA-61/SA-62) : intention, mémoire de conversation, outils, réponse.

Architecture hybride (voir docs/AGENT_ARCHITECTURE_DECISION.md) :
  1. Normalisation (arabizi/derja, accents) puis routage déterministe par mots entiers.
  2. Mémoire de conversation : le profil candidat partiel et la question en attente sont
     conservés entre les tours (table agent_conversation_states).
  3. Repli LLM optionnel (use_llm) : choisit UN outil en lecture seule parmi ceux activés.
     Le LLM ne peut jamais déclencher une opération qui modifie des données.
  4. Garde-fous (SA-63) avant chaque outil, réponse localisée construite uniquement
     à partir des résultats des outils.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from models.agent import AgentConversationState
from models.user import User
from schemas.agent import (
    AgentAskRequest,
    AgentAskResponse,
    AgentSourceCitation,
    AgentToolCallTrace,
    CandidateProfileInput,
)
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
    parse_profile_from_text,
    profile_has_hints,
    tool_catalog_conditions,
    tool_catalog_deadlines,
    tool_catalog_fees,
    tool_catalog_programs,
)
from services.answer_service import grounded_answer
from services.embedding_service import get_embedding_provider
from services.language_detect import detect_language
from services.llm_service import get_llm_service
from services.text_normalization import expand_for_retrieval, extract_entities

logger = logging.getLogger(__name__)

AWAITING_ORIENTATION = "orientation_profile"
_STATE_TTL = timedelta(hours=2)

# ---------------------------------------------------------------------------
# Level 1: deterministic router. Patterns apply to normalize_for_matching() output
# (lowercase, no accents, punctuation -> spaces) and always use word boundaries.
# ---------------------------------------------------------------------------

_APPLY_STEM = [r"\b(preinscri\w*|inscri\w*|postuler|candidater|apply|register|enrol\w*|nsajel\w*|nsajjel\w*|سجل\w*|التسجيل|تسجيل)\b"]
_APPLY_DESIRE = [
    r"\b(je veux|je voudrais|j aimerais|je souhaite|i want|i would like|i d like|nheb|n7eb|نحب|اريد|ابغى)\b",
    r"\b(preinscri\w*|inscri\w*)\s+moi\b",
    r"\b(sign me up|register me|enrol me)\b",
]
_HOW_TO = [r"\b(comment|how|procedure|etapes?|demarches?|modalites|كيف|kifash|kifech|kifach)\b"]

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
_FEES = [r"\b(frais|tarifs?|prix|couts?|montants?|tuition|fees?|bourses?|promotions?|combien|scolarite|price|cost|معاليم|مصاريف|9addech|3addech|قداش)\b"]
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
        if name in MUTATING_TOOLS:
            continue  # an LLM guess must never trigger a data modification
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
# Conversation memory (SA-66)
# ---------------------------------------------------------------------------


def _load_state(db: Session, memory_key: Optional[str]) -> Tuple[CandidateProfileInput, Optional[str]]:
    if not memory_key:
        return CandidateProfileInput(), None
    row = db.get(AgentConversationState, memory_key)
    if row is None:
        return CandidateProfileInput(), None
    updated = row.updated_at
    if updated is not None and updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    if updated is not None and datetime.now(timezone.utc) - updated > _STATE_TTL:
        return CandidateProfileInput(), None
    try:
        profile = CandidateProfileInput(**json.loads(row.profile_json or "{}"))
    except (ValueError, TypeError):
        profile = CandidateProfileInput()
    return profile, row.awaiting


def _save_state(db: Session, memory_key: Optional[str], profile: CandidateProfileInput, awaiting: Optional[str]) -> None:
    if not memory_key:
        return
    row = db.get(AgentConversationState, memory_key)
    if row is None:
        row = AgentConversationState(session_key=memory_key)
        db.add(row)
    row.profile_json = profile.model_dump_json(exclude_none=True)
    row.awaiting = awaiting
    row.updated_at = datetime.now(timezone.utc)
    db.commit()


def _default_academic_year(today: Optional[datetime] = None) -> str:
    """Upcoming intake: from September on, applications target next year's intake."""
    today = today or datetime.now(timezone.utc)
    start = today.year + 1 if today.month >= 9 else today.year
    return f"{start}/{start + 1}"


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

    stored_profile, awaiting = _load_state(db, memory_key)
    message_profile = parse_profile_from_text(req.query)
    profile = merge_profiles(stored_profile, message_profile, req.profile)

    intents = _detect_intents(normalized, has_program=bool(program_codes))
    if "orientation_recommend" not in intents:
        answering_question = awaiting == AWAITING_ORIENTATION and profile_has_hints(message_profile)
        describes_profile = not intents and sum(
            getattr(message_profile, f) is not None for f in ("diplome", "domaine", "objectifs", "moyenne")
        ) >= 2
        if req.profile is not None or answering_question or describes_profile:
            intents.insert(0, "orientation_recommend")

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
    needs_clarification = False
    missing_fields: List[str] = []
    pending_conf = None
    refused = False
    profile_used = False

    for tool_name in intents:
        allowed, guard_status, reason = check_tool_permission_and_rate(
            db,
            tool_name=tool_name,
            actor_role=actor_role,
            is_authenticated=is_authenticated,
            session_key=session_key,
            args_signature=f"{req.query}|{program_codes}|{institution_codes}",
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
            # Mutating action: never executed here; only a pending confirmation is created (SA-63).
            programs = _resolve_programs(db, program_codes=program_codes[:1]) if program_codes else []
            target_program = programs[0] if programs else None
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
                answer_parts.append(
                    msg(language, "prereg_need_program", codes=", ".join(active_program_codes(db)[:8]))
                )
            else:
                if years:
                    academic_year = years[0] if "/" in years[0] else f"{years[0]}/{int(years[0]) + 1}"
                else:
                    academic_year = latest_academic_year(target_program) or _default_academic_year()
                summary = msg(
                    language, "prereg_summary", name=target_program.name_fr, code=target_program.code, year=academic_year
                )
                pending_conf = create_pending_confirmation(
                    db,
                    session_key=session_key,
                    user_id=actor_user.id,  # guaranteed non-None: the guard requires auth
                    tool_name="pre_register",
                    payload={"program_id": target_program.id, "academic_year": academic_year},
                    summary=summary,
                )
                tool_traces.append(
                    AgentToolCallTrace(
                        tool_name=tool_name,
                        source_type="POSTGRES_APPLICATIONS",
                        status="needs_confirmation",
                        details="explicit_confirmation_required",
                    )
                )
                answer_parts.append(msg(language, "prereg_prepared", summary=summary))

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

    # Remember the profile collected so far; keep waiting for answers while it is incomplete.
    if profile_used:
        _save_state(db, memory_key, profile, AWAITING_ORIENTATION if needs_clarification and missing_fields else None)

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
        profile=profile if profile_used else None,
    )
