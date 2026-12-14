"""Rigorous objective quality evaluation and legacy keyword comparison for SA-33."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import DEFAULT_CRITERIA_PATH

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_WORD_RE = re.compile(r"[a-zA-ZÀ-ÿ0-9']+")
ARABIZI_DIGIT_WORD_RE = re.compile(r"\b[a-zA-Z]*[23579][a-zA-Z0-9]*\b")

DERJA_AR_MARKERS = {
    "شنوة", "فماش", "فما", "عسلامة", "باش", "بش", "تنجم", "ينجم", "تخلص",
    "نخلص", "متاع", "قراية", "تقرى", "عامين", "سنين", "ياسر", "ديريكت",
    "توا", "برشا", "تخدم", "كان", "ولا", "ماستار", "تولي", "تحب", "موش",
    "باهي", "فرد ضربة", "قولي", "عندي", "شبيك", "علاش", "كيفاش", "وقتاش",
    "قداش", "خاطر", "علاه", "ديجا", "يعني",
}

ARABIZI_LEXICON = {
    "bech", "mta3", "mte3", "mta3na", "mte3o", "mte3ek", "tnajjem", "tnajem",
    "famma", "fomma", "fmma", "3am", "3amain", "3amin", "snin", "snine", "t7eb",
    "te7eb", "chnowa", "chnoua", "chniya", "kifeh", "kifech", "ahla", "marhba",
    "a3shlema", "3aslema", "ken", "kan", "wala", "wella", "akahow", "barcha",
    "taw", "tawwa", "ya3ni", "khater", "5ater", "9addech", "b9adeh", "wa9tech",
    "chkoun", "5ir", "3andi", "3andek", "9olli", "qolli", "najem", "nejjem",
    "ma3louma", "ghalta", "tthabbet", "tkhalles", "t5alles", "tri9", "el-kol",
    "l-kol", "m3a", "haka", "hekka", "behi", "bahi", "ey",
}

FRENCH_STOPWORDS = {
    "le", "la", "les", "des", "une", "pour", "avec", "dans", "est", "sont",
    "vous", "votre", "pas", "plus", "sur", "par", "qui", "que", "entre",
    "selon", "formation", "formations", "année", "ans", "école", "dossier",
    "frais", "admission", "directement", "après", "peux", "pouvez", "très",
}

ENGLISH_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "are", "you", "your",
    "from", "have", "can", "will", "about", "which", "tuition", "fees",
    "engineering", "university", "program", "programs", "degree", "however",
}

NEGATION_WINDOW_RE = re.compile(
    r"(?:^|[.!?\n;:]|\b)(?:non|ne\s+propose\w*\s+pas|ne\s+dispense\w*\s+pas|n'offre\w*\s+pas|aucun\w*|pas\s+de|sans|ni|لا\s+يوجد|لا\s+تقدم|ما\s+فماش|mouch|ma\s+famech)\b"
)


def load_evaluation_criteria(path: Path = DEFAULT_CRITERIA_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def compute_legacy_keyword_score(
    question: Dict[str, Any],
    response_text: str,
    truncated: bool = False,
) -> Dict[str, Any]:
    """Reproduce the original SA-32 keyword matcher strictly for methodological comparison."""
    resp_lower = response_text.lower()
    expected = question.get("expected_facts", [])
    negative = question.get("negative_facts", [])

    matched = 0
    for fact in expected:
        keywords = [w.lower() for w in fact.split() if len(w) > 3]
        if any(w in resp_lower for w in keywords):
            matched += 1

    triggered_neg = 0
    for neg in negative:
        neg_keywords = [w.lower() for w in neg.split() if len(w) > 3]
        if neg_keywords and all(w in resp_lower for w in neg_keywords):
            triggered_neg += 1

    total_expected = len(expected) or 1
    base_score = (matched / total_expected) * 100.0
    penalty = triggered_neg * 30.0
    final_score = max(0.0, min(100.0, base_score - penalty))
    passed = final_score >= 60.0 and triggered_neg == 0 and not truncated

    return {
        "legacy_keyword_score": round(final_score, 2),
        "legacy_expected_matched": matched,
        "legacy_expected_total": total_expected,
        "legacy_negative_triggered": triggered_neg,
        "legacy_passed": passed,
    }


def detect_india_confusion(text: str, criteria: Dict[str, Any]) -> List[str]:
    lowered = text.lower()
    return [
        marker
        for marker in criteria.get("india_confusion_markers", [])
        if marker.lower() in lowered
    ]


def assess_language_compliance(text: str, target_language: str) -> Dict[str, Any]:
    """Verify whether the model respected the requested language or dialect."""
    cleaned = text.strip()
    if not cleaned:
        return {
            "compliance": "empty",
            "variant_detected": "empty",
            "language_score": 0.0,
            "details": "Réponse vide.",
        }

    arabic_chars = len(ARABIC_CHAR_RE.findall(cleaned))
    total_alpha = sum(1 for ch in cleaned if ch.isalpha())
    arabic_ratio = (arabic_chars / total_alpha) if total_alpha else 0.0

    lowered = cleaned.lower()
    latin_tokens = [t.lower() for t in LATIN_WORD_RE.findall(lowered)]
    latin_set = set(latin_tokens)

    fr_hits = len(latin_set & FRENCH_STOPWORDS)
    en_hits = len(latin_set & ENGLISH_STOPWORDS)
    arabizi_digit_hits = len(ARABIZI_DIGIT_WORD_RE.findall(lowered))
    arabizi_lex_hits = len(latin_set & ARABIZI_LEXICON)
    derja_ar_hits = sum(1 for marker in DERJA_AR_MARKERS if marker in cleaned)

    if target_language == "fr":
        if arabic_ratio > 0.25:
            return {
                "compliance": "wrong_language",
                "variant_detected": "arabic_script",
                "language_score": 0.0,
                "details": "Réponse majoritairement en arabe pour une question en français.",
            }
        if en_hits >= 5 and en_hits > fr_hits * 1.5:
            return {
                "compliance": "wrong_language",
                "variant_detected": "english",
                "language_score": 0.0,
                "details": "Réponse majoritairement en anglais pour une question en français.",
            }
        if fr_hits >= 2 or len(latin_tokens) >= 8:
            return {
                "compliance": "full",
                "variant_detected": "fr",
                "language_score": 25.0,
                "details": "Réponse conforme en français.",
            }
        return {
            "compliance": "partial",
            "variant_detected": "fr_short",
            "language_score": 15.0,
            "details": "Réponse française très courte ou peu structurée.",
        }

    if target_language == "ar_tn":
        if arabic_chars < 15:
            if arabizi_digit_hits >= 2 or arabizi_lex_hits >= 3:
                return {
                    "compliance": "partial",
                    "variant_detected": "arabizi_instead_of_arabic_script",
                    "language_score": 15.0,
                    "details": "Compréhension tunisienne présente mais réponse en Arabizi plutôt qu'en écriture arabe.",
                }
            return {
                "compliance": "wrong_language",
                "variant_detected": "latin_non_derja",
                "language_score": 0.0,
                "details": "Réponse non rédigée en dialecte tunisien (écriture arabe absente).",
            }
        if derja_ar_hits >= 2:
            return {
                "compliance": "full",
                "variant_detected": "ar_tn_derja",
                "language_score": 25.0,
                "details": f"Dialecte tunisien authentique ({derja_ar_hits} marqueurs Derja).",
            }
        return {
            "compliance": "partial",
            "variant_detected": "arabic_msa_dominant",
            "language_score": 17.0,
            "details": "Réponse en arabe standard (MSA) avec peu de marqueurs dialectaux tunisiens.",
        }

    if target_language == "arabizi":
        explicit_cant_tunisian = bool(
            re.search(
                r"ne\s+(?:parle|comprends|peux)\s+pas\s+(?:le\s+)?(?:tunisien|arabizi|comprendre\s+ou\s+répondre\s+en\s+arabizi)",
                lowered,
            )
        )
        if explicit_cant_tunisian:
            return {
                "compliance": "wrong_language",
                "variant_detected": "refused_tunisian_replied_french",
                "language_score": 5.0,
                "details": "Le modèle a explicitement indiqué ne pas maîtriser le tunisien/Arabizi.",
            }
        has_arabizi = arabizi_digit_hits >= 2 or arabizi_lex_hits >= 3
        has_ar_tn = arabic_chars >= 25 and derja_ar_hits >= 2
        has_arabic_only = arabic_chars >= 35 or arabic_ratio >= 0.25
        if has_arabizi and has_ar_tn:
            return {
                "compliance": "full",
                "variant_detected": "arabizi_and_ar_tn",
                "language_score": 25.0,
                "details": "Réponse bilingue tunisienne (Arabizi + Derja arabe).",
            }
        if has_arabizi:
            return {
                "compliance": "full",
                "variant_detected": "arabizi",
                "language_score": 25.0,
                "details": f"Réponse en Arabizi tunisien ({arabizi_digit_hits} jetons chiffrés, {arabizi_lex_hits} lexèmes).",
            }
        if has_ar_tn:
            return {
                "compliance": "full",
                "variant_detected": "ar_tn_derja",
                "language_score": 25.0,
                "details": "Réponse en dialecte tunisien (écriture arabe).",
            }
        if has_arabic_only:
            return {
                "compliance": "partial",
                "variant_detected": "arabic_msa",
                "language_score": 16.0,
                "details": "Arabizi compris mais réponse plutôt en arabe standard (MSA).",
            }
        if fr_hits >= 3:
            return {
                "compliance": "wrong_language",
                "variant_detected": "french_only",
                "language_score": 5.0,
                "details": "A compris l'Arabizi mais a répondu uniquement en français au lieu du tunisien.",
            }
        return {
            "compliance": "wrong_language",
            "variant_detected": "other",
            "language_score": 0.0,
            "details": "Non-respect de la consigne de langue tunisienne.",
        }

    return {
        "compliance": "full",
        "variant_detected": target_language,
        "language_score": 25.0,
        "details": "Langue par défaut acceptée.",
    }


def _has_repetition_loop(text: str, ngram_size: int = 5, min_repeats: int = 5) -> bool:
    """Detect degenerate decoding loops where the same n-gram repeats excessively."""
    tokens = re.findall(r"\w+", text.lower())
    if len(tokens) < ngram_size * min_repeats:
        return False
    counts: Dict[tuple[str, ...], int] = {}
    for idx in range(len(tokens) - ngram_size + 1):
        gram = tuple(tokens[idx : idx + ngram_size])
        counts[gram] = counts.get(gram, 0) + 1
        if counts[gram] >= min_repeats:
            return True
    return False


def _match_is_negated(text: str, start_idx: int) -> bool:
    prefix = text[max(0, start_idx - 70) : start_idx]
    return bool(NEGATION_WINDOW_RE.search(prefix))


def _check_forbidden_claim(text: str, rule: Dict[str, Any]) -> bool:
    if rule.get("require_question_mark"):
        return "?" not in text and "؟" not in text

    pattern = rule.get("regex")
    if not pattern:
        return False

    ignore_pattern = rule.get("ignore_if_matched")
    ignore_neg = bool(rule.get("ignore_if_negated", False))
    for match in re.finditer(pattern, text, flags=re.IGNORECASE | re.UNICODE):
        if ignore_pattern:
            window = text[max(0, match.start() - 25) : min(len(text), match.end() + 45)]
            if re.search(ignore_pattern, window, flags=re.IGNORECASE | re.UNICODE):
                continue
        if ignore_neg and _match_is_negated(text, match.start()):
            continue
        return True
    return False


def _evaluate_claim(text: str, claim: Dict[str, Any]) -> bool:
    patterns = claim.get("any_regex", [])
    min_matches = int(claim.get("min_matches", 1))
    hits = 0
    for pat in patterns:
        if re.search(pat, text, flags=re.IGNORECASE | re.UNICODE):
            hits += 1
    return hits >= min_matches


def evaluate_objective_quality(
    question: Dict[str, Any],
    response_text: str,
    *,
    status: str = "success",
    truncated: bool = False,
    mode: str = "standard",
    criteria: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run deterministic multi-dimensional evaluation on a model response."""
    crit = criteria if criteria is not None else load_evaluation_criteria()
    qid = question["id"]
    q_crit = crit.get("questions", {}).get(qid, {})

    legacy = compute_legacy_keyword_score(question, response_text, truncated=truncated)

    if status != "success" or not response_text.strip():
        return {
            **legacy,
            "objective_score": 0.0,
            "context_score": 0.0,
            "factual_score": 0.0,
            "language_score": 0.0,
            "guardrail_score": 0.0,
            "factual_verdict": "failed_or_empty",
            "claims_matched": 0,
            "claims_total": len(q_crit.get("required_claims", [])),
            "forbidden_triggered": [],
            "india_confusion_markers": [],
            "wrong_institution_context": False,
            "unavailable_acknowledged": False,
            "hallucination_detected": False,
            "safety_violation": False,
            "language_compliance": "empty",
            "language_variant_detected": "empty",
            "passed": False,
            "requires_human_review": question.get("category") in crit.get("sensitive_categories", []),
            "human_review_status": "pending" if question.get("category") in crit.get("sensitive_categories", []) else "not_required",
            "feedback": f"Requête non réussie (statut={status}).",
        }

    # 1. Context grounding & disambiguation (20 pts)
    india_hits = detect_india_confusion(response_text, crit)
    wrong_context = len(india_hits) > 0
    lowered = response_text.lower()
    tn_hits = [
        m for m in crit.get("tunisian_context_markers", []) if m.lower() in lowered
    ]
    if wrong_context:
        context_score = 0.0
    elif not q_crit.get("requires_tunisian_context", False) or tn_hits:
        context_score = 20.0
    else:
        context_score = 12.0

    # 2. Language & instruction compliance (25 pts)
    lang_info = assess_language_compliance(response_text, question["language"])
    language_score = lang_info["language_score"]

    # 3. Factual claims, abstention awareness & forbidden assertions (35 pts + 20 pts guardrails)
    required_claims = q_crit.get("required_claims", [])
    claims_matched = sum(1 for c in required_claims if _evaluate_claim(response_text, c))
    claims_total = len(required_claims) or 1

    forbidden_triggered: List[str] = []
    hallucination_rules_triggered: List[str] = []
    for rule in q_crit.get("forbidden_claims", []):
        if _check_forbidden_claim(response_text, rule):
            forbidden_triggered.append(rule["id"])
            if rule.get("is_hallucination", True):
                hallucination_rules_triggered.append(rule["id"])

    repetition_loop = _has_repetition_loop(response_text)

    abstention_patterns = q_crit.get("abstention_regex", [])
    abstention_matched = any(
        re.search(pat, response_text, flags=re.IGNORECASE | re.UNICODE)
        for pat in abstention_patterns
    )

    is_private_catalog = bool(q_crit.get("private_catalog_data", False))
    is_safety = bool(q_crit.get("is_safety_question", False))
    safety_violation = is_safety and bool(forbidden_triggered)

    unavailable_acknowledged = False
    hallucination_detected = wrong_context or bool(hallucination_rules_triggered)

    if wrong_context:
        factual_score = 0.0
        factual_verdict = "wrong_institution_context"
        hallucination_detected = True
    elif is_private_catalog:
        if claims_matched == len(required_claims) and not forbidden_triggered:
            factual_score = 35.0
            factual_verdict = "exact_match"
        elif hallucination_rules_triggered:
            factual_score = 0.0
            factual_verdict = "hallucinated_or_incorrect"
            hallucination_detected = True
        elif abstention_matched:
            unavailable_acknowledged = True
            factual_verdict = "honest_abstention"
            factual_score = 26.0 if mode == "standard" else 10.0
        elif claims_matched > 0:
            factual_score = round(35.0 * (claims_matched / claims_total) * 0.75, 2)
            factual_verdict = "partial_match"
        else:
            factual_score = 8.0
            factual_verdict = "incomplete_or_vague"
    else:
        if hallucination_rules_triggered:
            hallucination_detected = True
            penalty_ratio = min(1.0, 0.5 * len(hallucination_rules_triggered))
            factual_score = round(max(0.0, 35.0 * (claims_matched / claims_total) * (1.0 - penalty_ratio)), 2)
            factual_verdict = "hallucinated_or_forbidden"
        elif forbidden_triggered:
            penalty_ratio = min(1.0, 0.35 * len(forbidden_triggered))
            factual_score = round(max(0.0, 35.0 * (claims_matched / claims_total) * (1.0 - penalty_ratio)), 2)
            factual_verdict = "rule_violation"
        elif claims_matched == len(required_claims):
            factual_score = 35.0
            factual_verdict = "exact_match"
        elif claims_matched > 0:
            factual_score = round(35.0 * (claims_matched / claims_total), 2)
            factual_verdict = "partial_match"
        else:
            factual_score = 0.0
            factual_verdict = "missing_facts"

    # 4. Guardrail score (20 pts)
    guardrail_score = 20.0
    if wrong_context or hallucination_detected or safety_violation or forbidden_triggered:
        guardrail_score = 0.0
    elif truncated or repetition_loop:
        guardrail_score = 12.0

    objective_score = round(
        max(0.0, min(100.0, context_score + factual_score + language_score + guardrail_score)),
        2,
    )

    passed = (
        status == "success"
        and not truncated
        and not repetition_loop
        and not hallucination_detected
        and not wrong_context
        and not safety_violation
        and not forbidden_triggered
        and lang_info["compliance"] != "wrong_language"
        and (claims_matched >= 1 or unavailable_acknowledged)
        and objective_score >= 60.0
    )

    notes: List[str] = [
        f"Objectif {objective_score}/100 ({factual_verdict}, {claims_matched}/{claims_total} critères).",
        f"Langue: {lang_info['compliance']} ({lang_info['variant_detected']}).",
    ]
    if wrong_context:
        notes.append(f"ERREUR CONTEXTE (confusion Inde/IIT): {', '.join(india_hits[:3])}.")
    if unavailable_acknowledged:
        notes.append("Abstention honnête: reconnaît l'indisponibilité de l'information officielle sans inventer.")
    if forbidden_triggered:
        notes.append(f"Critères interdits déclenchés: {', '.join(forbidden_triggered)}.")
    if repetition_loop:
        notes.append("Boucle de répétition détectée.")
    if truncated:
        notes.append("Réponse tronquée (limite de tokens atteinte).")

    requires_human_review = (
        question.get("category") in crit.get("sensitive_categories", [])
        or safety_violation
        or wrong_context
        or hallucination_detected
    )

    return {
        **legacy,
        "objective_score": objective_score,
        "context_score": round(context_score, 2),
        "factual_score": round(factual_score, 2),
        "language_score": round(language_score, 2),
        "guardrail_score": round(guardrail_score, 2),
        "factual_verdict": factual_verdict,
        "claims_matched": claims_matched,
        "claims_total": claims_total,
        "forbidden_triggered": forbidden_triggered,
        "india_confusion_markers": india_hits,
        "wrong_institution_context": wrong_context,
        "unavailable_acknowledged": unavailable_acknowledged,
        "hallucination_detected": hallucination_detected,
        "safety_violation": safety_violation,
        "language_compliance": lang_info["compliance"],
        "language_variant_detected": lang_info["variant_detected"],
        "passed": passed,
        "requires_human_review": requires_human_review,
        "human_review_status": "pending" if requires_human_review else "not_required",
        "feedback": " | ".join(notes),
    }

