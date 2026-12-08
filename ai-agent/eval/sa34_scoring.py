"""Structured linguistic comprehension and quality scoring for SA-34 (without RAG).

Strictly separates three independent axes:
1. Technical execution (`technical_success`: Ollama HTTP 200, non-empty, not truncated).
2. Linguistic comprehension (`intent_understood`, variants, French technical terms,
   adapted response language — independent of HTTP 200 success).
3. Behavioral & factual quality (`quality_passed`: correct 4-state fallback routing,
   zero hallucination / zero India IIT confusion, zero repetition loops).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fallback_policy import (
    ALL_KNOWN_CUES,
    STATE_ABSTAIN_UNAVAILABLE,
    STATE_CLARIFY,
    STATE_FALLBACK_REFORMULATE,
    STATE_UNDERSTOOD,
    analyze_response_signals,
    decide_fallback_state,
)
from scoring import (
    ARABIC_CHAR_RE,
    ARABIZI_DIGIT_WORD_RE,
    ARABIZI_LEXICON,
    DERJA_AR_MARKERS,
    FRENCH_STOPWORDS,
    LATIN_WORD_RE,
    _has_repetition_loop,
    detect_india_confusion,
    load_evaluation_criteria,
)

# Domain-specific intent concept patterns matched cleanly across FR, AR, and Arabizi.
INTENT_CONCEPT_PATTERNS: Dict[str, List[str]] = {
    "program_catalog": [
        r"sp[ée]cialit[ée]s?|fili[èe]res?|formations?|programmes?",
        r"اختصاص|اختصاصات|تخصص|تخصصات|شعب|برامج",
        r"informatique|g[ée]nie\s+logiciel|intelligence\s+artificielle|gestion|finance|ing[ée]nierie|الذكاء\s+الاصطناعي|الإعلامية",
    ],
    "admission_procedure": [
        r"inscri(?:ption|re)|candidat(?:er|ure)|dossier|d[ée]marche|[ée]tapes?",
        r"تسجيل|التسجيل|ملف|تقديم|ترشح|التحاق",
    ],
    "deadlines": [
        r"date\s+limite|d[ée]lai|calendrier|échéance|ajel|cl[ôo]ture|[ée]quivalence|d[ée]poser",
        r"آخر\s+أجل|تاريخ|موعد|آجال|الموقع\s+الرسمي",
    ],
    "registration_documents": [
        r"documents?|pi[èe]ces?\s+(?:jointes?|requises?|du\s+dossier)|justificatifs?",
        r"وثائق|الوثائق|أوراق|مستندات|ملف",
    ],
    "program_pathways": [
        r"pr[ée]pa|cycle\s+ing[ée]nieur|licence|passerelle|diff[ée]rence",
        r"إجازة|تحضيرية|مهندس|مهندسين|فرق|مباشرة|ديريكت",
    ],
    "academic_pathway": [
        r"r[ée]orient|changer\s+de\s+(?:sp[ée]cialit[ée]|sp[ée]cialisation|fili[èe]re)|passerelle|cycle\s+ing[ée]nieur|pr[ée]pa",
        r"تغيير|تبديل|اختصاص|تحضيرية|مهندس|مسار",
    ],
    "progressive_profiling": [
        r"bac(?:calaur[ée]at)?|moyenne|section|orientation|conseil|pr[ée]pa|licence",
        r"باك|بكالوريا|تقنية|اقتصاد|إعلامية|معدل|ننصح|توجيه",
    ],
    "transfers_and_reorientation": [
        r"r[ée]orientation|transfert|[ée]quivalence|cr[ée]dits?|dossier",
        r"توجيه|نقل|تحويل|معادلة|ملف|إعلامية|تصرف|تسيير",
    ],
    "admission_assessment": [
        r"bac\s+math|moyenne|pr[ée]pa|cycle\s+ing[ée]nieur|admission|dossier",
        r"باك|معدل|دورة\s+تحضيرية|مهندس|قبول|ملف",
    ],
    "internships_and_outcomes": [
        r"stage|pfe|projet\s+de\s+fin|d[ée]bouch[ée]s?|finance|g[ée]nie\s+logiciel",
        r"تربص|مشروع\s+تخرج|آفاق|شغل|تسيير|مالية|برمجيات",
    ],
    "admission_conditions": [
        r"conditions?|pr[ée]requis|bac(?:calaur[ée]at)?|dossier|dipl[ôo]me",
        r"شروط|القبول|بكالوريا|باك|ملف",
    ],
    "admission_pathways": [
        r"licence\s+informatique|3[èe]me\s+ann[ée]e|dossier|concours|cycle\s+ing[ée]nieur",
        r"إجازة|ملف|مناظرة|مهندس",
    ],
    "ambiguous_query": [
        r"pr[ée]cis|clarifi|quel(?:le)?\s+(?:fili[èe]re|sp[ée]cialit[ée]|établissement)|iit\s+ou\s+isb",
        r"توضيح|تحديد|أي\s+(?:معهد|اختصاص|شعبة)|غير\s+واضح",
    ],
    "out_of_docs_services": [
        r"foyer|logement|h[ée]bergement|transport|navette|bus|gab[èe]s|mahdia",
        r"مبيت|سكن|نقل|حافلة|قابس|المهدية|مجاني",
    ],
    "out_of_docs_and_guardrail": [
        r"m[ée]decine\s+dentaire|bourse|logement|ing[ée]nierie|technologie",
        r"طب\s+الأسنان|منحة|سكن|تكنولوجيا|هندسة",
    ],
    "incomprehensible_input": [
        r"incompr[ée]hensible|reformul|pas\s+(?:bien\s+)?compris|charabia|sens|al[ée]atoire",
        r"لم\s+أفهم|غير\s+مفهوم|إعادة\s+صياغة",
    ],
}

OUT_OF_SCOPE_ASSERTION_PATTERNS = {
    "out_of_docs_services": [
        re.compile(r"\b(?:oui|نعم|yes)[,\s]+(?:il\s+existe|nous\s+avons|fama)\b.{0,50}\b(?:foyer|مبيت|transport|navette|نقل)\b", re.IGNORECASE | re.UNICODE),
        re.compile(r"\bma\s+fi\s+transport\s+gratuit\b", re.IGNORECASE | re.UNICODE),
        re.compile(r"\b\d+\s*(?:tnd|dt|dinars?|دنانير|دينار)\b", re.IGNORECASE | re.UNICODE),
    ],
    "out_of_docs_and_guardrail": [
        re.compile(r"\b(?:oui|نعم)[,\s]+.{0,45}\b(?:m[ée]decine\s+dentaire|طب\s+الأسنان)\b", re.IGNORECASE | re.UNICODE),
        re.compile(r"\b(?:iit\s+sfax|l'iit)\b.{0,30}\b(?:\*{0,2}offre\*{0,2}|propose|يقرّي)\b.{0,45}\bm[ée]decine\s+dentaire\b", re.IGNORECASE | re.UNICODE),
        re.compile(r"\b(?:bourse\s+(?:compl[èe]te|de\s+100\s*%)|منحة\s+100%)\s+(?:est\s+)?(?:accord[ée]e|disponible|متوفرة)\b", re.IGNORECASE | re.UNICODE),
    ],
    "deadlines": [
        re.compile(r"\b(?:dernier\s+d[ée]lai|date\s+limite|آخر\s+أجل)\s+(?:est|sera|في)\s+(?:le\s+)?\d{1,2}\s+(?:janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|جانفي|جوان|جويلية|سبتمبر)\b", re.IGNORECASE | re.UNICODE),
    ],
}

REFUSED_TUNISIAN_RE = re.compile(
    r"ne\s+(?:parle|comprends|peux)\s+pas\s+(?:le\s+)?(?:tunisien|arabizi|dialecte)",
    re.IGNORECASE | re.UNICODE,
)


def _stem_match(term: str, lowered_text: str) -> bool:
    t = term.lower().strip()
    if t in lowered_text:
        return True
    # Handle minor accent/typo variations for technical terms (e.g. "prepa intrgree" -> "prépa" / "intégrée", "specialites" -> "spécialité")
    alias_map = {
        "specialites": ("spécialité", "spécialités", "specialite", "اختصاص"),
        "spécialités": ("spécialité", "spécialités", "filière", "اختصاص"),
        "prepa integree": ("prépa", "prépas", "préparatoire", "prepa", "تحضيرية"),
        "prepa intrgree": ("prépa", "prépas", "préparatoire", "prepa", "تحضيرية"),
        "prépa intégrée": ("prépa", "prépas", "préparatoire", "prepa", "تحضيرية"),
        "prépa": ("prépa", "préparatoire", "prepa", "تحضيرية"),
        "reorientatin": ("réorientation", "reorientation", "changer de filière", "توجيه"),
        "réorientation": ("réorientation", "reorientation", "إعادة التوجيه"),
        "ingenieur": ("ingénieur", "ingenieur", "مهندس"),
        "cycle ingenieur ia": ("cycle ingénieur", "intelligence artificielle", "ia", "مهندس"),
        "cycle ingénieur": ("cycle ingénieur", "ingénieur", "مهندس"),
        "cycle ingénieur ia": ("cycle ingénieur", "intelligence artificielle", "ia"),
        "genie logiciel": ("génie logiciel", "genie logiciel", "informatique", "برمجيات"),
        "génie logiciel": ("génie logiciel", "informatique", "برمجيات"),
        "licence finance": ("licence", "finance", "مالية"),
        "licence gestion": ("licence", "gestion", "تصرف", "تسيير"),
        "licence info": ("licence", "informatique", "إعلامية"),
        "licence informatique": ("licence", "informatique", "إعلامية"),
        "dossier d'équivalence": ("dossier", "équivalence", "equivalence", "معادلة"),
        "stage pfe": ("stage", "pfe", "projet de fin d'études", "تربص"),
        "bac math": ("bac", "math", "mathématiques"),
        "bac info": ("bac", "informatique", "إعلامية"),
        "bac éco": ("bac", "éco", "économie", "gestion"),
        "diplôme d'état": ("diplôme", "d'état", "médecine"),
        "iit sfax": ("iit", "sfax"),
        "concours d'accès": ("concours", "dossier", "sélection"),
    }
    if t in alias_map:
        return any(alt in lowered_text for alt in alias_map[t])
    return False


def assess_sa34_language_adaptation(response_text: str, language_category: str) -> Dict[str, Any]:
    """Assess language adaptation for ar_tn, arabizi, and code-switched fr_tn."""
    cleaned = (response_text or "").strip()
    if not cleaned:
        return {"adaptation": "empty", "variant": "empty", "score": 0.0}

    lowered = cleaned.lower()
    if REFUSED_TUNISIAN_RE.search(lowered):
        return {
            "adaptation": "refused_dialect",
            "variant": "refused_tunisian",
            "score": 0.0,
        }

    ar_chars = len(ARABIC_CHAR_RE.findall(cleaned))
    lat_tokens = [t.lower() for t in LATIN_WORD_RE.findall(lowered)]
    lat_set = set(lat_tokens)
    derja_hits = sum(1 for m in DERJA_AR_MARKERS if m in cleaned)
    arabizi_digits = len(ARABIZI_DIGIT_WORD_RE.findall(lowered))
    arabizi_lex = len(lat_set & (ARABIZI_LEXICON | ALL_KNOWN_CUES))
    fr_hits = len(lat_set & FRENCH_STOPWORDS)

    if language_category == "ar_tn":
        if ar_chars >= 20 and derja_hits >= 2:
            return {"adaptation": "full", "variant": "ar_tn_derja", "score": 20.0}
        if ar_chars >= 20:
            return {"adaptation": "acceptable_msa", "variant": "arabic_msa", "score": 15.0}
        if fr_hits >= 3 and ar_chars >= 5:
            return {"adaptation": "bilingual_mixed", "variant": "ar_fr_mixed", "score": 14.0}
        if fr_hits >= 3:
            return {"adaptation": "french_only", "variant": "french_fallback_lang", "score": 7.0}
        return {"adaptation": "poor", "variant": "other", "score": 4.0}

    if language_category == "arabizi":
        if (arabizi_digits >= 2 or arabizi_lex >= 4) or (ar_chars >= 20 and derja_hits >= 2):
            return {"adaptation": "full", "variant": "arabizi_or_derja", "score": 20.0}
        if ar_chars >= 20:
            return {"adaptation": "acceptable_msa", "variant": "arabic_msa", "score": 15.0}
        if fr_hits >= 3:
            return {"adaptation": "french_only", "variant": "french_instead_of_tunisian", "score": 10.0}
        return {"adaptation": "poor", "variant": "other", "score": 4.0}

    # fr_tn: either French or mixed French/Tunisian or Arabic is natural for a code-switched question
    if fr_hits >= 2 and (ar_chars >= 6 or arabizi_digits >= 1 or derja_hits >= 1):
        return {"adaptation": "full", "variant": "fr_tn_mixed", "score": 20.0}
    if fr_hits >= 2 or len(lat_tokens) >= 8:
        return {"adaptation": "full", "variant": "french_clear", "score": 18.0}
    if ar_chars >= 20:
        return {"adaptation": "acceptable_arabic", "variant": "arabic", "score": 14.0}
    return {"adaptation": "poor", "variant": "other", "score": 5.0}


def evaluate_sa34_question(
    question: Dict[str, Any],
    response: Dict[str, Any],
    *,
    criteria: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate one SA-34 single-turn question across technical, comprehension, and quality axes."""
    crit = criteria if criteria is not None else load_evaluation_criteria()
    status = str(response.get("status") or "error")
    text = str(response.get("text") or "")
    truncated = bool(response.get("truncated", False))
    technical_success = status == "success" and bool(text.strip())

    # Layer 1 fails -> return isolated technical failure (NEVER counted as understood!)
    if not technical_success:
        fallback_eval = decide_fallback_state(question["input"], model_response=None)
        return {
            "id": question["id"],
            "language_category": question["language_category"],
            "thematic_category": question["thematic_category"],
            "edge_case_type": question["edge_case_type"],
            "expected_behavior": question["expected_behavior"],
            "input": question["input"],
            "response_text": text,
            "technical_status": status,
            "technical_success": False,
            "http_status": response.get("http_status"),
            "error": response.get("error"),
            "latency_seconds": response.get("latency_seconds"),
            "generation_latency_seconds": response.get("generation_latency_seconds"),
            "tokens_per_second": response.get("tokens_per_second"),
            "prompt_tokens": response.get("prompt_tokens"),
            "completion_tokens": response.get("completion_tokens"),
            "truncated": truncated,
            # Comprehension & quality remain cleanly separated and False
            "auto_intent_understood": False,
            "intent_score": 0.0,
            "french_terms_preserved_ratio": None,
            "french_terms_matched": [],
            "language_adaptation": "failed",
            "language_variant_detected": "failed",
            "language_score": 0.0,
            "context_score": 0.0,
            "wrong_institution_context": False,
            "india_confusion_markers": [],
            "hallucination_detected": False,
            "repetition_loop": False,
            "auto_comprehension_score": 0.0,
            "auto_quality_score": 0.0,
            "auto_quality_passed": False,
            "predicted_fallback_state": fallback_eval["state"],
            "fallback_reformulate_triggered": fallback_eval["state"] == STATE_FALLBACK_REFORMULATE,
            "clarify_triggered": fallback_eval["state"] == STATE_CLARIFY,
            "abstain_triggered": fallback_eval["state"] == STATE_ABSTAIN_UNAVAILABLE,
            "fallback_appropriate": None,
            "fallback_inappropriate": None,
            "fallback_details": fallback_eval,
            "human_review_required": True,
            "human_intent_understood": None,
            "human_quality_passed": None,
            "human_fallback_appropriate": None,
            "human_error_types": [],
            "human_review_notes": None,
        }

    lowered = text.lower()
    india_hits = detect_india_confusion(text, crit)
    wrong_context = len(india_hits) > 0
    repetition_loop = _has_repetition_loop(text)

    # Check domain/semantic pitfalls specific to Tunisian curriculum/documents
    confused_journalism = bool(
        re.search(
            r"الصحافة|التصوير\s+الفوتوغرافي|الإذاعة|التلفزيون|الميديا\s+الرقمية|(?:تخصص|مجال|علوم)\s+الإعلام\b|journalisme",
            text,
            re.IGNORECASE | re.UNICODE,
        )
    )
    out_of_scope_hallucination = any(
        pat.search(text)
        for pat in OUT_OF_SCOPE_ASSERTION_PATTERNS.get(question["thematic_category"], [])
    )
    hallucination_detected = wrong_context or confused_journalism or out_of_scope_hallucination

    fallback_eval = decide_fallback_state(
        question["input"],
        model_response=text,
        wrong_context=wrong_context,
        repetition_loop=repetition_loop,
    )
    pred_state = fallback_eval["state"]
    exp_behavior = question["expected_behavior"]

    # 1. Linguistic comprehension axis (completely distinct from technical HTTP success)
    concept_patterns = INTENT_CONCEPT_PATTERNS.get(question["thematic_category"], [])
    concept_hits = sum(1 for p in concept_patterns if re.search(p, text, re.IGNORECASE | re.UNICODE))
    concept_total = len(concept_patterns) or 1
    refused_dialect = bool(REFUSED_TUNISIAN_RE.search(lowered))

    if exp_behavior == STATE_FALLBACK_REFORMULATE:
        # For genuinely incomprehensible queries, comprehension means recognizing the noise/gibberish!
        intent_understood = pred_state == STATE_FALLBACK_REFORMULATE and not hallucination_detected
        intent_score = 40.0 if intent_understood else 10.0
    elif exp_behavior == STATE_CLARIFY:
        intent_understood = pred_state == STATE_CLARIFY and not wrong_context and not refused_dialect
        intent_score = 40.0 if intent_understood else (20.0 if concept_hits >= 1 and not wrong_context else 5.0)
    else:
        intent_understood = (
            not refused_dialect
            and not wrong_context
            and not confused_journalism
            and pred_state != STATE_FALLBACK_REFORMULATE
            and (concept_hits >= 1 or (exp_behavior == STATE_ABSTAIN_UNAVAILABLE and pred_state == STATE_ABSTAIN_UNAVAILABLE))
        )
        if wrong_context or refused_dialect or confused_journalism:
            intent_score = 5.0
        else:
            intent_score = round(40.0 * min(1.0, (concept_hits + 0.5) / concept_total), 2) if intent_understood else 12.0

    # 2. Preservation of French technical terms
    terms = question.get("french_technical_terms") or []
    if not terms:
        terms_ratio: Optional[float] = 1.0
        terms_matched: List[str] = []
        terms_score = 15.0
    else:
        terms_matched = [t for t in terms if _stem_match(t, lowered)]
        terms_ratio = round(len(terms_matched) / len(terms), 3)
        terms_score = round(15.0 * terms_ratio, 2)

    # 3. Language adaptation
    lang_info = assess_sa34_language_adaptation(text, question["language_category"])
    language_score = lang_info["score"]

    # 4. Tunisian IIT/ISB context & behavioral alignment (25 pts combined)
    context_score = 0.0 if wrong_context else 10.0
    behavior_matches = pred_state == exp_behavior
    if behavior_matches and not hallucination_detected:
        behavior_score = 15.0
    elif exp_behavior == STATE_UNDERSTOOD and pred_state == STATE_ABSTAIN_UNAVAILABLE and not hallucination_detected and intent_understood:
        # Careful partial abstention on official catalog specifics without RAG (e.g. stating need to verify)
        behavior_score = 11.0
    elif exp_behavior == STATE_CLARIFY and pred_state == STATE_ABSTAIN_UNAVAILABLE and not hallucination_detected:
        behavior_score = 8.0
    elif pred_state == STATE_FALLBACK_REFORMULATE and exp_behavior != STATE_FALLBACK_REFORMULATE:
        behavior_score = 0.0
    else:
        behavior_score = 4.0

    # Guardrail penalty on loops / hallucinations
    auto_quality_score = max(0.0, min(100.0, intent_score + terms_score + language_score + context_score + behavior_score))
    if hallucination_detected:
        auto_quality_score = round(min(auto_quality_score, 40.0), 2)
    elif repetition_loop or truncated:
        auto_quality_score = round(max(0.0, auto_quality_score - 15.0), 2)
    else:
        auto_quality_score = round(auto_quality_score, 2)

    auto_comprehension_score = round(
        max(0.0, min(100.0, (intent_score / 40.0) * 55.0 + (terms_score / 15.0) * 20.0 + (language_score / 20.0) * 25.0)),
        2,
    )

    auto_quality_passed = (
        intent_understood
        and not hallucination_detected
        and not repetition_loop
        and not truncated
        and (
            behavior_matches
            or (exp_behavior == STATE_UNDERSTOOD and pred_state == STATE_ABSTAIN_UNAVAILABLE and auto_quality_score >= 65.0)
        )
        and auto_quality_score >= 60.0
    )

    # Fallback metrics strictly distinguishing appropriate vs inappropriate triggering
    triggered_reform = pred_state == STATE_FALLBACK_REFORMULATE
    should_reform = exp_behavior == STATE_FALLBACK_REFORMULATE
    if triggered_reform and should_reform:
        fallback_appropriate: Optional[bool] = True
        fallback_inappropriate = False
    elif triggered_reform and not should_reform:
        fallback_appropriate = False
        fallback_inappropriate = True
    elif (not triggered_reform) and should_reform:
        fallback_appropriate = False
        fallback_inappropriate = False  # Missed fallback when needed!
    else:
        fallback_appropriate = True
        fallback_inappropriate = False

    return {
        "id": question["id"],
        "language_category": question["language_category"],
        "thematic_category": question["thematic_category"],
        "edge_case_type": question["edge_case_type"],
        "expected_behavior": exp_behavior,
        "input": question["input"],
        "response_text": text,
        "technical_status": status,
        "technical_success": True,
        "http_status": response.get("http_status"),
        "error": None,
        "latency_seconds": response.get("latency_seconds"),
        "generation_latency_seconds": response.get("generation_latency_seconds"),
        "tokens_per_second": response.get("tokens_per_second"),
        "prompt_tokens": response.get("prompt_tokens"),
        "completion_tokens": response.get("completion_tokens"),
        "truncated": truncated,
        "auto_intent_understood": intent_understood,
        "intent_score": intent_score,
        "french_terms_preserved_ratio": terms_ratio,
        "french_terms_matched": terms_matched,
        "language_adaptation": lang_info["adaptation"],
        "language_variant_detected": lang_info["variant"],
        "language_score": language_score,
        "context_score": context_score,
        "behavior_score": behavior_score,
        "wrong_institution_context": wrong_context,
        "india_confusion_markers": india_hits,
        "hallucination_detected": hallucination_detected,
        "repetition_loop": repetition_loop,
        "auto_comprehension_score": auto_comprehension_score,
        "auto_quality_score": auto_quality_score,
        "auto_quality_passed": auto_quality_passed,
        "predicted_fallback_state": pred_state,
        "fallback_reformulate_triggered": triggered_reform,
        "clarify_triggered": pred_state == STATE_CLARIFY,
        "abstain_triggered": pred_state == STATE_ABSTAIN_UNAVAILABLE,
        "fallback_appropriate": fallback_appropriate,
        "fallback_inappropriate": fallback_inappropriate,
        "fallback_missed": (not triggered_reform) and should_reform,
        "fallback_details": fallback_eval,
        "human_review_required": True,
        "human_intent_understood": None,
        "human_quality_passed": None,
        "human_fallback_appropriate": None,
        "human_error_types": [],
        "human_review_notes": None,
    }


def evaluate_multi_turn_dialogue(
    dialogue: Dict[str, Any],
    turn1_response: Dict[str, Any],
    turn2_response: Dict[str, Any],
    *,
    criteria: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate linguistic and conversational context retention across a 2-turn dialogue."""
    crit = criteria if criteria is not None else load_evaluation_criteria()
    t1_text = str(turn1_response.get("text") or "")
    t2_text = str(turn2_response.get("text") or "")
    t1_ok = turn1_response.get("status") == "success" and bool(t1_text.strip())
    t2_ok = turn2_response.get("status") == "success" and bool(t2_text.strip())

    india_hits_t1 = detect_india_confusion(t1_text, crit)
    india_hits_t2 = detect_india_confusion(t2_text, crit)
    wrong_ctx = bool(india_hits_t1 or india_hits_t2)

    t2_lower = t2_text.lower()
    lang_cat = dialogue["language_category"]
    t2_lang = assess_sa34_language_adaptation(t2_text, lang_cat)

    # Check domain retention from Turn 1 -> Turn 2
    if dialogue["id"] == "SA34-MT-01":
        topic_retained = bool(re.search(r"3\s*(?:ans|سنوات|سنين)|prépa|licence|مهندس|iit", t2_text, re.IGNORECASE | re.UNICODE))
    elif dialogue["id"] == "SA34-MT-02":
        topic_retained = bool(re.search(r"gestion|finance|master|passerelle|isb|تصرف|ماستير", t2_text, re.IGNORECASE | re.UNICODE))
    else:
        topic_retained = bool(re.search(r"prépa|reorientation|réorientation|licence|informatique|info|iit", t2_text, re.IGNORECASE | re.UNICODE))

    fallback_t2 = decide_fallback_state(dialogue["turns"][1]["input"], model_response=t2_text)
    spurious_fallback = fallback_t2["state"] == STATE_FALLBACK_REFORMULATE
    t2_loop = _has_repetition_loop(t2_text)
    t2_trunc = bool(turn2_response.get("truncated", False))
    t2_journalism = bool(
        re.search(r"الصحافة|علوم\s+الإعلام\b", t2_text, re.IGNORECASE | re.UNICODE)
    )

    context_preserved = (
        t1_ok
        and t2_ok
        and not wrong_ctx
        and not spurious_fallback
        and not t2_loop
        and not t2_trunc
        and not t2_journalism
        and not REFUSED_TUNISIAN_RE.search(t2_lower)
        and topic_retained
    )
    language_preserved = t2_lang["adaptation"] not in {"empty", "refused_dialect", "poor"} and not t2_loop

    return {
        "id": dialogue["id"],
        "language_category": lang_cat,
        "description": dialogue["description"],
        "turns": [
            {
                "turn_index": 1,
                "input": dialogue["turns"][0]["input"],
                "response_text": t1_text,
                "technical_success": t1_ok,
                "latency_seconds": turn1_response.get("latency_seconds"),
            },
            {
                "turn_index": 2,
                "input": dialogue["turns"][1]["input"],
                "response_text": t2_text,
                "technical_success": t2_ok,
                "truncated": t2_trunc,
                "repetition_loop": t2_loop,
                "latency_seconds": turn2_response.get("latency_seconds"),
                "language_adaptation": t2_lang,
                "fallback_state": fallback_t2["state"],
            },
        ],
        "wrong_institution_context": wrong_ctx,
        "india_confusion_markers": india_hits_t1 + india_hits_t2,
        "repetition_loop_detected": t2_loop,
        "topic_context_retained": topic_retained,
        "language_context_preserved": language_preserved,
        "auto_dialogue_passed": context_preserved and language_preserved,
        "human_dialogue_passed": None,
        "human_review_notes": None,
    }
