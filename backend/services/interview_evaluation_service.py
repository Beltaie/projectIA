"""Evaluation engine comparing interactive interview answers against grading criteria (SA-80)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.errors import AppError
from models.catalog import Program
from models.interview_bank import (
    InterviewEvaluationCriterion,
    InterviewQuestion,
    InterviewQuestionCriterion,
)
from models.interview_evaluation import InterviewEvaluationReport
from models.interview_session import InteractiveInterviewSession, InterviewSessionTurn
from models.user import User
from schemas.interview_evaluation import (
    ESTIMATED_LEVEL_LABELS,
    REPORT_STATUS_LABELS,
    CriterionScoreOut,
    InterviewEvaluateRequest,
    InterviewEvaluationReportOut,
    InterviewReportReviewRequest,
    TurnEvaluationOut,
    UnreliableTurnAlertOut,
)
from services.interactive_interview_service import _ensure_session_view_access
from services.llm_service import get_llm_service

logger = logging.getLogger(__name__)

_MANAGER_ROLES = {"RESPONSABLE", "ADMINISTRATEUR"}

_STOPWORDS = frozenset(
    {
        "le", "la", "les", "de", "des", "du", "un", "une", "et", "ou", "est", "sont",
        "en", "dans", "pour", "sur", "avec", "par", "que", "qui", "quoi", "ce", "cette",
        "ces", "mon", "ma", "mes", "son", "sa", "ses", "nous", "vous", "ils", "elles",
        "je", "tu", "il", "elle", "on", "ne", "pas", "plus", "tres", "bien", "fait",
        "faire", "etre", "avoir", "aller", "comme", "aussi", "mais", "donc", "car",
        "the", "and", "for", "with", "that", "this", "from", "into", "your", "are",
    }
)

_NON_ANSWER_RE = re.compile(
    r"^(?:"
    r"je\s+ne\s+sais\s+pas|ne\s+sais\s+pas|aucune\s+id[eé]e|pas\s+d[' ]?id[eé]e|"
    r"rien|aucun|nsp|idk|i\s+don'?t\s+know|no\s+idea|pass|skip|"
    r"oui|non|ok|okay|d'accord|merci|bonjour|bonsoir|test|blabla|asdf+"
    r")[\s.!?,;:]*$",
    re.IGNORECASE,
)

_UNRELIABLE_REASON_MESSAGES = {
    "skipped": "Question passée par le candidat sans réponse.",
    "empty_answer": "Réponse vide : aucune matière à évaluer.",
    "insufficient_or_non_informative": "Réponse trop courte ou non informative pour être évaluée de façon fiable.",
    "off_topic_or_unverifiable": "Réponse sans lien vérifiable avec les concepts attendus ou potentiellement hors sujet.",
    "missing_reference_baseline": "Aucun critère ou élément de référence disponible pour noter cette réponse objectivement.",
    "llm_marked_unreliable": "L'évaluateur signale une réponse ambiguë ou impossible à noter de manière fiable.",
}


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^\w\s]", " ", stripped.lower()).strip()


def _meaningful_tokens(text: str) -> Set[str]:
    norm = _normalize_text(text)
    tokens: Set[str] = set()
    for tok in norm.split():
        if len(tok) < 3 or tok in _STOPWORDS or tok.isdigit():
            continue
        tokens.add(tok)
    return tokens


def _token_matches(expected_tok: str, answer_tokens: Set[str]) -> bool:
    if expected_tok in answer_tokens:
        return True
    if len(expected_tok) >= 5:
        stem = expected_tok[:5]
        return any(ans.startswith(stem) for ans in answer_tokens if len(ans) >= 5)
    return False


def _match_key_point(key_point: str, answer_norm: str, answer_tokens: Set[str]) -> bool:
    kp_norm = _normalize_text(key_point)
    if not kp_norm:
        return False
    if kp_norm in answer_norm:
        return True
    kp_tokens = _meaningful_tokens(key_point)
    if not kp_tokens:
        return False
    matched = sum(1 for t in kp_tokens if _token_matches(t, answer_tokens))
    threshold = 1 if len(kp_tokens) <= 2 else max(2, (len(kp_tokens) * 3 + 4) // 5)
    return matched >= threshold


def _extract_json_dict(raw_text: str) -> Optional[Dict[str, Any]]:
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


def _excerpt(text: Optional[str], limit: int = 160) -> Optional[str]:
    if not text:
        return None
    cleaned = " ".join(text.split())
    return cleaned if len(cleaned) <= limit else f"{cleaned[:limit - 1]}…"


def _evaluate_turn_deterministic(
    turn: InterviewSessionTurn,
    *,
    program_name: str,
    has_active_criteria: bool,
) -> Dict[str, Any]:
    answer_raw = (turn.candidate_answer or "").strip()
    answer_norm = _normalize_text(answer_raw)
    answer_tokens = _meaningful_tokens(answer_raw)
    key_points = [str(kp).strip() for kp in (turn.expected_key_points or []) if str(kp).strip()]
    ref_answer = (turn.expected_reference_answer or "").strip()

    # 1. Reliability & evaluability gates
    if turn.answer_status == "SKIPPED":
        return {
            "reliability_status": "UNRELIABLE",
            "unreliable_reasons": ["skipped"],
            "awarded_score": None,
            "score_percent": None,
            "confidence": 1.0,
            "matched_key_points": [],
            "missing_key_points": key_points,
            "feedback": _UNRELIABLE_REASON_MESSAGES["skipped"],
        }

    if not answer_raw:
        return {
            "reliability_status": "UNRELIABLE",
            "unreliable_reasons": ["empty_answer"],
            "awarded_score": None,
            "score_percent": None,
            "confidence": 1.0,
            "matched_key_points": [],
            "missing_key_points": key_points,
            "feedback": _UNRELIABLE_REASON_MESSAGES["empty_answer"],
        }

    if _NON_ANSWER_RE.match(answer_raw) or len(answer_tokens) < 3:
        return {
            "reliability_status": "UNRELIABLE",
            "unreliable_reasons": ["insufficient_or_non_informative"],
            "awarded_score": None,
            "score_percent": None,
            "confidence": 0.9,
            "matched_key_points": [],
            "missing_key_points": key_points,
            "feedback": _UNRELIABLE_REASON_MESSAGES["insufficient_or_non_informative"],
        }

    if not ref_answer and not key_points and not has_active_criteria:
        return {
            "reliability_status": "UNRELIABLE",
            "unreliable_reasons": ["missing_reference_baseline"],
            "awarded_score": None,
            "score_percent": None,
            "confidence": 0.2,
            "matched_key_points": [],
            "missing_key_points": [],
            "feedback": _UNRELIABLE_REASON_MESSAGES["missing_reference_baseline"],
        }

    ref_tokens = _meaningful_tokens(ref_answer)
    kp_tokens = _meaningful_tokens(" ".join(key_points))
    question_tokens = _meaningful_tokens(turn.question_text)
    topic_tokens = _meaningful_tokens(turn.topic or "")
    prog_tokens = _meaningful_tokens(program_name)

    domain_vocab = ref_tokens | kp_tokens | question_tokens | topic_tokens
    if turn.question_type in {"MOTIVATION", "GENERAL"}:
        domain_vocab |= prog_tokens

    domain_overlap = sum(1 for t in domain_vocab if _token_matches(t, answer_tokens))
    # Detect unrelated / off-topic chatter when reference/key points exist.
    if domain_overlap == 0 and (len(ref_tokens) >= 3 or len(kp_tokens) >= 2):
        return {
            "reliability_status": "UNRELIABLE",
            "unreliable_reasons": ["off_topic_or_unverifiable"],
            "awarded_score": None,
            "score_percent": None,
            "confidence": 0.3,
            "matched_key_points": [],
            "missing_key_points": key_points,
            "feedback": _UNRELIABLE_REASON_MESSAGES["off_topic_or_unverifiable"],
        }

    matched_kp = [kp for kp in key_points if _match_key_point(kp, answer_norm, answer_tokens)]
    missing_kp = [kp for kp in key_points if kp not in matched_kp]

    kp_ratio = (len(matched_kp) / len(key_points)) if key_points else 0.0
    if ref_tokens:
        ref_hits = sum(1 for t in ref_tokens if _token_matches(t, answer_tokens))
        target_hits = max(1.0, min(len(ref_tokens), 8) * 0.55)
        ref_ratio = min(1.0, ref_hits / target_hits)
    else:
        q_hits = sum(1 for t in (question_tokens | topic_tokens) if _token_matches(t, answer_tokens))
        ref_ratio = min(1.0, q_hits / max(1.0, min(len(question_tokens), 5) * 0.5))

    depth_factor = min(1.0, len(answer_tokens) / 8.0)

    if key_points:
        ratio = 0.65 * kp_ratio + 0.25 * ref_ratio + 0.10 * depth_factor
        reliability = "RELIABLE" if len(answer_tokens) >= 4 else "PARTIAL"
        confidence = 0.85 if ref_answer else 0.75
    elif ref_tokens:
        ratio = 0.75 * ref_ratio + 0.25 * depth_factor
        reliability = "RELIABLE" if len(answer_tokens) >= 5 else "PARTIAL"
        confidence = 0.75
    else:
        ratio = 0.60 * ref_ratio + 0.40 * depth_factor
        reliability = "PARTIAL"
        confidence = 0.55

    ratio = max(0.0, min(1.0, ratio))
    max_sc = float(turn.max_score)
    awarded = round(ratio * max_sc, 2)
    pct = round(ratio * 100.0, 2)

    if matched_kp and not missing_kp:
        feedback = f"Tous les points clés attendus sont couverts ({len(matched_kp)}/{len(key_points)})."
    elif matched_kp:
        feedback = (
            f"Éléments couverts : {len(matched_kp)}/{len(key_points)}. "
            f"Notions à approfondir : {', '.join(missing_kp[:3])}."
        )
    elif missing_kp:
        feedback = f"Notions clés attendues absentes ou insuffisamment formulées ({', '.join(missing_kp[:3])})."
    else:
        feedback = f"Réponse évaluée par rapport au contenu attendu ({pct:.0f} %)."

    return {
        "reliability_status": reliability,
        "unreliable_reasons": [],
        "awarded_score": awarded,
        "score_percent": pct,
        "confidence": confidence,
        "matched_key_points": matched_kp,
        "missing_key_points": missing_kp,
        "feedback": feedback,
    }


async def _evaluate_turn_with_llm(
    turn: InterviewSessionTurn,
    *,
    program_name: str,
    det_result: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Optional local Ollama assessment; returns (llm_override_or_None, llm_used)."""
    if det_result["reliability_status"] == "UNRELIABLE" and det_result["unreliable_reasons"][0] in {
        "skipped",
        "empty_answer",
        "insufficient_or_non_informative",
    }:
        return None, False

    key_points_txt = ", ".join(turn.expected_key_points or []) or "Non spécifiés"
    prompt = (
        "Tu es un évaluateur académique objectif pour SmartCampus (IIT / ISB, Sfax).\n"
        f"Formation : {program_name}\n"
        f"Question (#{turn.question_order}, {turn.difficulty}, {turn.question_type}) : {turn.question_text}\n"
        f"Réponse de référence : {turn.expected_reference_answer or 'Non spécifiée'}\n"
        f"Points clés attendus : {key_points_txt}\n"
        f"Réponse du candidat : {turn.candidate_answer or ''}\n\n"
        "Évalue la réponse sans inventer de faits. Si la réponse est incohérente, hors sujet ou impossible à noter "
        "de façon fiable, mets evaluable=false.\n"
        'Réponds en JSON strict : {"evaluable": true, "unreliable_reason": null, '
        '"score_ratio": 0.0, "matched_key_points": [], "missing_key_points": [], "comment": "..."}'
    )
    try:
        res = await get_llm_service().generate_chat_reply(prompt, language="fr", history=None)
        parsed = _extract_json_dict(res.get("answer", ""))
        if not parsed:
            return None, False
        if parsed.get("evaluable") is False:
            reason_txt = str(parsed.get("unreliable_reason") or "").strip()
            return {
                "reliability_status": "UNRELIABLE",
                "unreliable_reasons": ["llm_marked_unreliable"],
                "awarded_score": None,
                "score_percent": None,
                "confidence": 0.4,
                "matched_key_points": [],
                "missing_key_points": list(turn.expected_key_points or []),
                "feedback": reason_txt or _UNRELIABLE_REASON_MESSAGES["llm_marked_unreliable"],
            }, True

        raw_ratio = float(parsed.get("score_ratio", 0.0))
        llm_ratio = max(0.0, min(1.0, raw_ratio))
        det_ratio = (
            (det_result["score_percent"] / 100.0)
            if det_result["score_percent"] is not None
            else llm_ratio
        )
        # Hybrid blend prevents an overly generous LLM score from bypassing missing key points.
        blended_ratio = round(0.5 * det_ratio + 0.5 * llm_ratio, 4)
        max_sc = float(turn.max_score)
        comment = str(parsed.get("comment") or "").strip() or det_result["feedback"]
        matched_kp = det_result["matched_key_points"] or [
            str(x).strip() for x in (parsed.get("matched_key_points") or []) if str(x).strip()
        ]
        missing_kp = det_result["missing_key_points"] or [
            str(x).strip() for x in (parsed.get("missing_key_points") or []) if str(x).strip()
        ]
        return {
            "reliability_status": "RELIABLE",
            "unreliable_reasons": [],
            "awarded_score": round(blended_ratio * max_sc, 2),
            "score_percent": round(blended_ratio * 100.0, 2),
            "confidence": 0.85,
            "matched_key_points": matched_kp,
            "missing_key_points": missing_kp,
            "feedback": comment,
        }, True
    except Exception as exc:
        logger.warning("Local Ollama answer evaluation fallback to deterministic: %s", exc)
        return None, False


def _match_rubric_level(rubric_levels: List[Dict[str, Any]], awarded_score: float) -> Optional[str]:
    for lvl in rubric_levels or []:
        try:
            min_s = float(lvl["min_score"])
            max_s = float(lvl["max_score"])
            if min_s <= awarded_score <= max_s:
                return str(lvl.get("label") or lvl.get("level") or "")
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _criterion_matches_turn_heuristically(criterion: InterviewEvaluationCriterion, turn_eval: Dict[str, Any]) -> bool:
    cname = _normalize_text(f"{criterion.code or ''} {criterion.name}")
    qtype = turn_eval["question_type"]
    if any(k in cname for k in ("motiv", "projet", "objecti")):
        return qtype == "MOTIVATION"
    if any(k in cname for k in ("tech", "algo", "base", "donnee", "code", "logiciel", "architecture")):
        return qtype in {"TECHNICAL", "CASE_STUDY"}
    if any(k in cname for k in ("cas", "analys", "resolution", "synthese")):
        return qtype in {"CASE_STUDY", "TECHNICAL", "GENERAL"}
    return True


def _compute_criterion_scores(
    db: Session,
    *,
    program_id: int,
    turns: List[InterviewSessionTurn],
    turn_evals: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    criteria = list(
        db.scalars(
            select(InterviewEvaluationCriterion)
            .where(
                InterviewEvaluationCriterion.program_id == program_id,
                InterviewEvaluationCriterion.is_active.is_(True),
            )
            .order_by(InterviewEvaluationCriterion.display_order, InterviewEvaluationCriterion.id)
        ).all()
    )
    if not criteria:
        return []

    bank_q_ids = [t.bank_question_id for t in turns if t.bank_question_id is not None]
    links_by_criterion: Dict[int, Dict[int, float]] = {}
    if bank_q_ids:
        links = db.scalars(
            select(InterviewQuestionCriterion).where(InterviewQuestionCriterion.question_id.in_(bank_q_ids))
        ).all()
        for link in links:
            links_by_criterion.setdefault(link.criterion_id, {})[link.question_id] = float(link.weight)

    turn_by_id = {t.id: t for t in turns}
    results: List[Dict[str, Any]] = []

    for c in criteria:
        linked_q_weights = links_by_criterion.get(c.id, {})
        direct_pairs: List[Tuple[Dict[str, Any], float]] = []
        inferred_pairs: List[Tuple[Dict[str, Any], float]] = []

        for ev in turn_evals:
            t_obj = turn_by_id[ev["turn_id"]]
            if t_obj.bank_question_id is not None and t_obj.bank_question_id in linked_q_weights:
                direct_pairs.append((ev, linked_q_weights[t_obj.bank_question_id]))
            elif _criterion_matches_turn_heuristically(c, ev):
                inferred_pairs.append((ev, 1.0))

        if direct_pairs:
            used_pairs = direct_pairs
            attribution = "direct_link"
        elif inferred_pairs:
            used_pairs = inferred_pairs
            attribution = "inferred_from_session"
        else:
            used_pairs = [(ev, 1.0) for ev in turn_evals]
            attribution = "inferred_from_session" if turn_evals else "none"

        evaluable = [(ev, w) for ev, w in used_pairs if ev["score_percent"] is not None]
        unreliable_cnt = sum(1 for ev, _ in used_pairs if ev["reliability_status"] == "UNRELIABLE")

        if not evaluable:
            results.append(
                CriterionScoreOut(
                    criterion_id=c.id,
                    code=c.code,
                    name=c.name,
                    max_score=float(c.max_score),
                    weight=float(c.weight),
                    awarded_score=None,
                    score_percent=None,
                    rubric_level_label="Non évaluable",
                    attribution="none" if not used_pairs else attribution,
                    evaluated_turns_count=0,
                    unreliable_turns_count=unreliable_cnt,
                    observation="Aucune réponse fiable disponible pour évaluer ce critère.",
                ).model_dump()
            )
            continue

        total_w = sum(w for _, w in evaluable)
        weighted_pct = round(sum(ev["score_percent"] * w for ev, w in evaluable) / total_w, 2)
        awarded = round((weighted_pct / 100.0) * float(c.max_score), 2)
        rubric_label = _match_rubric_level(list(c.rubric_levels or []), awarded)

        obs = (
            f"Note indicative {awarded:.2f}/{float(c.max_score):.2f} ({weighted_pct:.1f} %) "
            f"sur {len(evaluable)} réponse(s) évaluable(s)"
        )
        if unreliable_cnt:
            obs += f" ; {unreliable_cnt} réponse(s) non fiable(s) exclue(s)."

        results.append(
            CriterionScoreOut(
                criterion_id=c.id,
                code=c.code,
                name=c.name,
                max_score=float(c.max_score),
                weight=float(c.weight),
                awarded_score=awarded,
                score_percent=weighted_pct,
                rubric_level_label=rubric_label,
                attribution=attribution,
                evaluated_turns_count=len(evaluable),
                unreliable_turns_count=unreliable_cnt,
                observation=obs,
            ).model_dump()
        )

    return results


def _determine_level(
    *,
    reliable_count: int,
    reliability_rate: float,
    overall_score_percent: Optional[float],
) -> str:
    if reliable_count == 0 or overall_score_percent is None or reliability_rate < 30.0:
        return "INSUFFICIENT_DATA"
    if overall_score_percent >= 80.0:
        return "EXCELLENT"
    if overall_score_percent >= 65.0:
        return "GOOD"
    if overall_score_percent >= 45.0:
        return "INTERMEDIATE"
    return "BEGINNER"


def _build_synthesis(
    *,
    program_name: str,
    estimated_level: str,
    overall_score_percent: Optional[float],
    evaluable_score_percent: Optional[float],
    reliability_rate: float,
    criterion_scores: List[Dict[str, Any]],
    turn_evals: List[Dict[str, Any]],
    unreliable_alerts: List[Dict[str, Any]],
) -> Tuple[List[str], List[str], str]:
    strengths: List[str] = []
    weaknesses: List[str] = []

    for cs in criterion_scores:
        pct = cs.get("score_percent")
        if pct is None:
            weaknesses.append(f"Critère « {cs['name']} » impossible à noter faute de réponse fiable.")
        elif pct >= 65.0:
            strengths.append(f"Critère « {cs['name']} » maîtrisé ({pct:.1f} % — {cs['awarded_score']:.2f}/{cs['max_score']:.2f}).")
        elif pct < 50.0:
            weaknesses.append(f"Critère « {cs['name']} » fragile ({pct:.1f} % — {cs['awarded_score']:.2f}/{cs['max_score']:.2f}).")

    for ev in turn_evals:
        topic_lbl = ev.get("topic") or f"Question #{ev['question_order']}"
        pct = ev.get("score_percent")
        if ev["reliability_status"] == "UNRELIABLE":
            continue
        if pct is not None and pct >= 70.0 and ev["matched_key_points"]:
            strengths.append(
                f"Bonne maîtrise sur « {topic_lbl} » ({', '.join(ev['matched_key_points'][:2])})."
            )
        elif pct is not None and pct < 50.0:
            miss = f" (notions manquantes : {', '.join(ev['missing_key_points'][:2])})" if ev["missing_key_points"] else ""
            weaknesses.append(f"Difficulté constatée sur « {topic_lbl} » ({pct:.1f} %){miss}.")

    if unreliable_alerts:
        weaknesses.append(
            f"{len(unreliable_alerts)} question(s) n'ont pas pu être évaluées de façon fiable (vérification humaine nécessaire)."
        )

    # Deduplicate keeping order
    strengths = list(dict.fromkeys(strengths))[:8]
    weaknesses = list(dict.fromkeys(weaknesses))[:8]

    level_label = ESTIMATED_LEVEL_LABELS.get(estimated_level, estimated_level)
    if estimated_level == "INSUFFICIENT_DATA":
        summary = (
            f"Entretien pour {program_name} : {level_label}. "
            f"Seulement {reliability_rate:.0f} % des réponses sont exploitables ; une révision humaine est indispensable."
        )
    else:
        summary = (
            f"Synthèse pour {program_name} : {level_label} "
            f"(score global indicatif : {overall_score_percent:.1f} %, "
            f"score sur réponses évaluables : {evaluable_score_percent:.1f} %, "
            f"fiabilité : {reliability_rate:.0f} %)."
        )
        if unreliable_alerts:
            orders = ", ".join(f"#{a['question_order']}" for a in unreliable_alerts)
            summary += f" Attention : les réponses aux questions {orders} n'ont pas pu être évaluées de façon fiable."

    return strengths, weaknesses, summary


def _serialize_report(
    report: InterviewEvaluationReport,
    *,
    include_expected_key_points: bool,
) -> InterviewEvaluationReportOut:
    sanitized_turns: List[TurnEvaluationOut] = []
    for raw in report.turn_evaluations or []:
        item = dict(raw)
        if not include_expected_key_points:
            item["matched_key_points"] = []
            item["missing_key_points"] = []
        sanitized_turns.append(TurnEvaluationOut(**item))

    return InterviewEvaluationReportOut(
        id=report.id,
        session_id=report.session_id,
        session_number=report.session.session_number if report.session else None,
        application_id=report.application_id,
        application_number=report.application.application_number if report.application else None,
        program_id=report.program_id,
        program_code=report.program.code if report.program else None,
        program_name=report.program.name_fr if report.program else None,
        evaluation_method=report.evaluation_method,
        status=report.status,
        status_label=REPORT_STATUS_LABELS.get(report.status, report.status),
        estimated_level=report.estimated_level,
        estimated_level_label=ESTIMATED_LEVEL_LABELS.get(report.estimated_level, report.estimated_level),
        overall_score_percent=float(report.overall_score_percent) if report.overall_score_percent is not None else None,
        evaluable_score_percent=float(report.evaluable_score_percent) if report.evaluable_score_percent is not None else None,
        reliability_rate_percent=float(report.reliability_rate_percent),
        total_turns_count=report.total_turns_count,
        reliable_turns_count=report.reliable_turns_count,
        unreliable_turns_count=report.unreliable_turns_count,
        requires_human_review=report.requires_human_review,
        criterion_scores=[CriterionScoreOut(**cs) for cs in (report.criterion_scores or [])],
        turn_evaluations=sanitized_turns,
        strengths=list(report.strengths or []),
        weaknesses=list(report.weaknesses or []),
        unreliable_turns=[UnreliableTurnAlertOut(**ut) for ut in (report.unreliable_turns or [])],
        warnings=list(report.warnings or []),
        summary_text=report.summary_text,
        reviewer_comment=report.reviewer_comment,
        reviewed_at=report.reviewed_at,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def _load_report_by_session(db: Session, session_id: int) -> Optional[InterviewEvaluationReport]:
    return db.scalar(
        select(InterviewEvaluationReport)
        .options(
            selectinload(InterviewEvaluationReport.session),
            selectinload(InterviewEvaluationReport.application),
            selectinload(InterviewEvaluationReport.program),
        )
        .where(InterviewEvaluationReport.session_id == session_id)
    )


async def evaluate_interview_session_and_generate_report(
    db: Session,
    session_id: int,
    actor: User,
    payload: InterviewEvaluateRequest,
) -> InterviewEvaluationReportOut:
    session = db.scalar(
        select(InteractiveInterviewSession)
        .options(
            selectinload(InteractiveInterviewSession.application),
            selectinload(InteractiveInterviewSession.program).selectinload(Program.institution),
            selectinload(InteractiveInterviewSession.turns),
        )
        .where(InteractiveInterviewSession.id == session_id)
    )
    if session is None:
        raise AppError("Session d'entretien introuvable.", status_code=404, code="interview_session_not_found")
    include_expected = _ensure_session_view_access(session, actor)

    if session.status != "COMPLETED":
        raise AppError(
            "L'entretien interactif doit être terminé (COMPLETED) avant de générer le rapport d'évaluation.",
            status_code=409,
            code="interview_session_not_completed",
        )

    existing_report = _load_report_by_session(db, session.id)
    if existing_report is not None and not payload.force_recompute:
        return _serialize_report(existing_report, include_expected_key_points=include_expected)

    turns = sorted(session.turns, key=lambda t: t.question_order)
    if not turns:
        raise AppError("Aucune question enregistrée dans cette session.", status_code=400, code="empty_interview_session")

    active_criteria_count = len(
        db.scalars(
            select(InterviewEvaluationCriterion.id).where(
                InterviewEvaluationCriterion.program_id == session.program_id,
                InterviewEvaluationCriterion.is_active.is_(True),
            )
        ).all()
    )
    has_active_criteria = active_criteria_count > 0

    warnings: List[str] = []
    if not has_active_criteria:
        warnings.append(
            "Aucun critère d'évaluation actif n'est configuré pour cette formation : l'évaluation repose uniquement sur les questions."
        )

    program_name = session.program.name_fr if session.program else f"Formation #{session.program_id}"
    turn_evals: List[Dict[str, Any]] = []
    unreliable_alerts: List[Dict[str, Any]] = []
    any_llm_used = False
    llm_fallback_noted = False

    for turn in turns:
        ev = _evaluate_turn_deterministic(
            turn,
            program_name=program_name,
            has_active_criteria=has_active_criteria,
        )
        if payload.use_llm:
            llm_ev, used = await _evaluate_turn_with_llm(turn, program_name=program_name, det_result=ev)
            if used and llm_ev is not None:
                ev = llm_ev
                any_llm_used = True
            elif not used and ev["reliability_status"] != "UNRELIABLE" and not llm_fallback_noted:
                warnings.append(
                    "L'évaluation par LLM local (Ollama) était indisponible : évaluation déterministe appliquée."
                )
                llm_fallback_noted = True

        excerpt_val = _excerpt(turn.candidate_answer)
        turn_record = TurnEvaluationOut(
            turn_id=turn.id,
            question_order=turn.question_order,
            topic=turn.topic,
            difficulty=turn.difficulty,
            question_type=turn.question_type,
            question_text=turn.question_text,
            candidate_answer_excerpt=excerpt_val,
            answer_status=turn.answer_status,
            max_score=float(turn.max_score),
            awarded_score=ev["awarded_score"],
            score_percent=ev["score_percent"],
            reliability_status=ev["reliability_status"],
            unreliable_reasons=ev["unreliable_reasons"],
            confidence=ev["confidence"],
            matched_key_points=ev["matched_key_points"],
            missing_key_points=ev["missing_key_points"],
            feedback=ev["feedback"],
        ).model_dump()
        turn_evals.append(turn_record)

        if ev["reliability_status"] == "UNRELIABLE":
            reason_code = ev["unreliable_reasons"][0] if ev["unreliable_reasons"] else "insufficient_or_non_informative"
            alert = UnreliableTurnAlertOut(
                question_order=turn.question_order,
                topic=turn.topic,
                answer_status=turn.answer_status,
                reliability_status=ev["reliability_status"],
                unreliable_reasons=ev["unreliable_reasons"],
                candidate_answer_excerpt=excerpt_val,
                message=_UNRELIABLE_REASON_MESSAGES.get(reason_code, ev["feedback"]),
            ).model_dump()
            unreliable_alerts.append(alert)

    criterion_scores = _compute_criterion_scores(
        db,
        program_id=session.program_id,
        turns=turns,
        turn_evals=turn_evals,
    )

    total_cnt = len(turn_evals)
    unreliable_cnt = len(unreliable_alerts)
    reliable_cnt = total_cnt - unreliable_cnt
    reliability_rate = round((reliable_cnt / total_cnt) * 100.0, 2) if total_cnt > 0 else 0.0

    total_possible = sum(ev["max_score"] for ev in turn_evals)
    evaluable_possible = sum(ev["max_score"] for ev in turn_evals if ev["awarded_score"] is not None)
    evaluable_earned = sum(ev["awarded_score"] for ev in turn_evals if ev["awarded_score"] is not None)

    evaluable_score_pct = (
        round((evaluable_earned / evaluable_possible) * 100.0, 2)
        if evaluable_possible > 0 and reliable_cnt > 0
        else None
    )
    overall_score_pct = (
        round((evaluable_earned / total_possible) * 100.0, 2)
        if total_possible > 0 and reliable_cnt > 0
        else None
    )

    estimated_level = _determine_level(
        reliable_count=reliable_cnt,
        reliability_rate=reliability_rate,
        overall_score_percent=overall_score_pct,
    )

    if unreliable_cnt > 0:
        warnings.append(
            f"{unreliable_cnt} réponse(s) sur {total_cnt} impossible(s) à évaluer de façon fiable : validation humaine requise."
        )

    strengths, weaknesses, summary_text = _build_synthesis(
        program_name=program_name,
        estimated_level=estimated_level,
        overall_score_percent=overall_score_pct,
        evaluable_score_percent=evaluable_score_pct,
        reliability_rate=reliability_rate,
        criterion_scores=criterion_scores,
        turn_evals=turn_evals,
        unreliable_alerts=unreliable_alerts,
    )

    eval_method = "HYBRID" if any_llm_used else "DETERMINISTIC"
    requires_human_review = True

    if existing_report is None:
        report = InterviewEvaluationReport(
            session_id=session.id,
            application_id=session.application_id,
            program_id=session.program_id,
            evaluated_by_id=actor.id,
            evaluation_method=eval_method,
            status="GENERATED",
            estimated_level=estimated_level,
            overall_score_percent=overall_score_pct,
            evaluable_score_percent=evaluable_score_pct,
            reliability_rate_percent=reliability_rate,
            total_turns_count=total_cnt,
            reliable_turns_count=reliable_cnt,
            unreliable_turns_count=unreliable_cnt,
            requires_human_review=requires_human_review,
            criterion_scores=criterion_scores,
            turn_evaluations=turn_evals,
            strengths=strengths,
            weaknesses=weaknesses,
            unreliable_turns=unreliable_alerts,
            warnings=warnings,
            summary_text=summary_text,
        )
        db.add(report)
    else:
        report = existing_report
        report.evaluated_by_id = actor.id
        report.evaluation_method = eval_method
        report.status = "GENERATED"
        report.estimated_level = estimated_level
        report.overall_score_percent = overall_score_pct
        report.evaluable_score_percent = evaluable_score_pct
        report.reliability_rate_percent = reliability_rate
        report.total_turns_count = total_cnt
        report.reliable_turns_count = reliable_cnt
        report.unreliable_turns_count = unreliable_cnt
        report.requires_human_review = requires_human_review
        report.criterion_scores = criterion_scores
        report.turn_evaluations = turn_evals
        report.strengths = strengths
        report.weaknesses = weaknesses
        report.unreliable_turns = unreliable_alerts
        report.warnings = warnings
        report.summary_text = summary_text
        report.reviewer_id = None
        report.reviewer_comment = None
        report.reviewed_at = None

    db.commit()
    loaded = _load_report_by_session(db, session.id)
    return _serialize_report(loaded, include_expected_key_points=include_expected)


def get_interview_evaluation_report(
    db: Session,
    session_id: int,
    actor: User,
) -> InterviewEvaluationReportOut:
    session = db.scalar(
        select(InteractiveInterviewSession)
        .options(selectinload(InteractiveInterviewSession.program))
        .where(InteractiveInterviewSession.id == session_id)
    )
    if session is None:
        raise AppError("Session d'entretien introuvable.", status_code=404, code="interview_session_not_found")
    include_expected = _ensure_session_view_access(session, actor)

    report = _load_report_by_session(db, session_id)
    if report is None:
        raise AppError(
            "Aucun rapport d'évaluation n'a encore été généré pour cet entretien.",
            status_code=404,
            code="interview_report_not_found",
        )
    return _serialize_report(report, include_expected_key_points=include_expected)


def review_interview_evaluation_report(
    db: Session,
    session_id: int,
    actor: User,
    payload: InterviewReportReviewRequest,
) -> InterviewEvaluationReportOut:
    if actor.role not in _MANAGER_ROLES:
        raise AppError(
            "Seuls les responsables et administrateurs peuvent valider un rapport d'entretien.",
            status_code=403,
            code="forbidden",
        )
    session = db.scalar(
        select(InteractiveInterviewSession)
        .options(selectinload(InteractiveInterviewSession.program))
        .where(InteractiveInterviewSession.id == session_id)
    )
    if session is None:
        raise AppError("Session d'entretien introuvable.", status_code=404, code="interview_session_not_found")
    _ensure_session_view_access(session, actor)

    report = _load_report_by_session(db, session_id)
    if report is None:
        raise AppError(
            "Aucun rapport d'évaluation n'a encore été généré pour cet entretien.",
            status_code=404,
            code="interview_report_not_found",
        )

    report.status = payload.status
    report.reviewer_id = actor.id
    report.reviewer_comment = payload.reviewer_comment
    report.reviewed_at = datetime.now(timezone.utc)
    if payload.status == "VALIDATED":
        report.requires_human_review = False
    else:
        report.requires_human_review = True

    db.commit()
    loaded = _load_report_by_session(db, session_id)
    return _serialize_report(loaded, include_expected_key_points=True)


def list_interview_evaluation_reports(
    db: Session,
    actor: User,
    *,
    program_id: Optional[int] = None,
    status_filter: Optional[str] = None,
) -> List[InterviewEvaluationReportOut]:
    if actor.role not in _MANAGER_ROLES:
        raise AppError(
            "Accès réservé aux responsables et administrateurs.",
            status_code=403,
            code="forbidden",
        )
    stmt = (
        select(InterviewEvaluationReport)
        .join(InterviewEvaluationReport.program)
        .options(
            selectinload(InterviewEvaluationReport.session),
            selectinload(InterviewEvaluationReport.application),
            selectinload(InterviewEvaluationReport.program),
        )
    )
    if actor.role == "RESPONSABLE":
        stmt = stmt.where(Program.institution_id == actor.institution_id)
    if program_id is not None:
        stmt = stmt.where(InterviewEvaluationReport.program_id == program_id)
    if status_filter:
        clean_st = status_filter.strip().upper()
        if clean_st not in REPORT_STATUS_LABELS:
            raise AppError("Statut de rapport invalide.", status_code=400, code="invalid_report_status")
        stmt = stmt.where(InterviewEvaluationReport.status == clean_st)

    rows = db.scalars(stmt.order_by(InterviewEvaluationReport.created_at.desc())).all()
    return [_serialize_report(r, include_expected_key_points=True) for r in rows]
