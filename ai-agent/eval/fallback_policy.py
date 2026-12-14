"""Measurable 4-state fallback decision policy for SA-34 (without RAG).

Strictly distinguishes the four operational states required by SA-34:
- ``understood``
- ``clarify``
- ``fallback_reformulate``
- ``abstain_unavailable``

Design principle:
A lexical analyzer alone is NEVER treated as sufficient proof of incomprehension.
User queries written in Tunisian Arabic (ar_tn), Arabizi, or mixed French/Tunisian
(fr_tn) are never redirected to fallback solely because of their language or
unknown dialect spelling. Incomprehension requires corroborated multi-signal
evidence (structural noise / non-linguistic anomalies combined with model signals).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from scoring import ARABIZI_LEXICON, DERJA_AR_MARKERS

STATE_UNDERSTOOD = "understood"
STATE_CLARIFY = "clarify"
STATE_FALLBACK_REFORMULATE = "fallback_reformulate"
STATE_ABSTAIN_UNAVAILABLE = "abstain_unavailable"

VALID_FALLBACK_STATES = frozenset(
    {
        STATE_UNDERSTOOD,
        STATE_CLARIFY,
        STATE_FALLBACK_REFORMULATE,
        STATE_ABSTAIN_UNAVAILABLE,
    }
)

FALLBACK_REFORMULATION_MESSAGE = (
    "Désolé, je n'ai pas bien compris votre question. Pourriez-vous la reformuler "
    "en français afin que je puisse vous apporter une réponse plus précise ?"
)

SA34_ARABIC_DIALECT_EXTRA = {
    "شنيّا", "شنوّة", "شنوة", "شكون", "أينا", "أحسن", "قداش", "وقتاش", "كيفاش",
    "عسلامة", "نحب", "نجم", "تنجم", "تنحمش", "نسجّل", "نسجل", "باش", "برشا",
    "متاع", "متاعو", "متاعها", "فيها", "هيا", "باهي", "باهية", "فماش", "فما",
    "ديريكت", "توا", "توّا", "نبدل", "نبدّل", "خير", "كي", "نكمّل", "نكمل",
    "السوم", "يبداو", "نستنّى", "الوثائق", "اللازمة", "لازمين", "نعمل",
    "الاختصاص", "الاختصاصات", "المعهد", "الإجازة", "الإعلامية", "التسجيل",
    "صفاقس", "مبيت", "باك", "نلقى", "ندخل", "يقرّي", "مازال",
}

SA34_ARABIZI_EXTRA = {
    "chnowa", "chnoua", "chniya", "kifech", "kifeh", "kifh", "wa9tech", "waqtech",
    "najem", "njaem", "najm", "tnajem", "tnajjem", "nsajel", "nsajjel", "mawjoudin",
    "fel", "fi", "fiya", "fiha", "famma", "foma", "lazmin", "lazim", "lel", "bin",
    "far9", "bech", "nwalli", "3andi", "n7eb", "na3mel", "7adh", "7kaya", "mte3ha",
    "reorientatin", "reorientation", "ena", "3aslema", "ahla", "na9ra", "na3ref",
    "afa9", "ba3d", "ekher", "ajel", "sbe7", "kol", "youm", "men", "w", "walla",
    "mazelt", "fet", "n9addem", "nkamalha", "nkamal", "tansa7ni", "9adeh", "ta3tini",
    "prepa", "integree", "specialites", "ingenieur",
}

FRENCH_AND_DOMAIN_CUES = {
    "iit", "isb", "sfax", "institut", "université", "licence", "prepa", "prépa",
    "intrgree", "intégrée", "ingenieur", "ingénieur", "cycle", "ia", "informatique",
    "gestion", "finance", "génie", "logiciel", "admission", "inscription", "documents",
    "spécialités", "specialites", "conditions", "dossier", "équivalence", "equivalance",
    "réorientation", "reorientation", "stage", "pfe", "diplôme", "diplome", "diplom",
    "bac", "éco", "math", "maths", "technique", "concours", "bourse", "logement",
    "transport", "médecine", "dentaire", "quelles", "quels", "comment", "quand",
    "combien", "pour", "dans", "avec", "après", "est-ce", "est", "que", "c'est",
    "quoi", "les", "des", "une", "mon", "pourrais", "veux", "voudrais", "connaître",
    "savoir", "bonjour", "faire", "cette", "filière", "programme", "validation",
}

ALL_KNOWN_CUES = (
    DERJA_AR_MARKERS
    | SA34_ARABIC_DIALECT_EXTRA
    | ARABIZI_LEXICON
    | SA34_ARABIZI_EXTRA
    | FRENCH_AND_DOMAIN_CUES
)

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
TOKEN_RE = re.compile(r"[\w'\u0600-\u06FF]+", re.UNICODE)
REPEAT_CHAR_RE = re.compile(r"(.)\1{2,}", re.UNICODE)
ALT_AR_GIBBERISH_RE = re.compile(r"^([\u0600-\u06FF]{1,2})\1{2,}$")
ARABIZI_MIXED_RE = re.compile(r"^(?=.*[a-zA-Z])(?=.*[235789])[a-zA-Z0-9']+$")
LATIN_VOWEL_RE = re.compile(r"[aeiouyàâäéèêëîïôöùûü]", re.IGNORECASE)

GROUNDED_TOPIC_TERMS = {
    "iit", "isb", "sfax", "licence", "prepa", "prépa", "intrgree", "intégrée",
    "ingenieur", "ingénieur", "master", "gestion", "finance", "informatique",
    "إعلامية", "الإعلامية", "تحضيرية", "إجازة", "الإجازة", "المعهد", "تسجيل",
    "التسجيل", "inscription", "admission", "documents", "وثائق", "الوثائق",
    "اختصاص", "اختصاصات", "الاختصاص", "الاختصاصات", "spécialités", "specialites",
    "bac", "باك", "réorientation", "reorientatin", "equivalence", "équivalence",
    "pfe", "stage", "مبيت", "transport", "médecine", "bourse",
}

AMBIGUOUS_DEICTIC_RE = re.compile(
    r"\b(?:fiha|fiya|mte3ha|el\s+7kaya|faire\s+ça|pour\s+cette\s+filière|"
    r"dès\s+le\s+mois\s+prochain|cette\s+filière|فيها|متاعو|متاعها|هيا)\b",
    re.IGNORECASE | re.UNICODE,
)

MODEL_REFORMULATION_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in (
        r"je\s+n'ai\s+pas\s+(?:bien\s+)?compris",
        r"je\s+n'arrive\s+pas\s+[àa]\s+comprendre",
        r"difficile\s+[àa]\s+comprendre",
        r"(?:pourriez|pouvez)-vous\s+(?:la\s+)?reformuler",
        r"merci\s+de\s+reformuler",
        r"question\s+(?:est\s+)?incompr[ée]hensible",
        r"ne\s+semble\s+pas\s+avoir\s+de\s+sens",
        r"suite\s+(?:de\s+)?(?:caract[èe]res|lettres|mots)\s+(?:al[ée]atoires|sans\s+sens)",
        r"charabia",
        r"لم\s+أفهم|غير\s+مفهوم|غير\s+واضح(?:ة)?\s+(?:تمامًا|أبدًا)|إعادة\s+صياغة|صياغة\s+السؤال",
        r"ma\s+fhemtech|manajamtch\s+nefhem",
    )
]

MODEL_CLARIFY_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in (
        r"(?:pourriez|pouvez)-vous\s+pr[ée]ciser",
        r"merci\s+de\s+pr[ée]ciser",
        r"de\s+quelle?\s+(?:fili[èe]re|sp[ée]cialit[ée]|formation|[ée]cole|[ée]tablissement|d[ée]marche)",
        r"(?:dire\s+le\s+nom\s+de|pr[ée]ciser)\s+la\s+(?:fili[èe]re|sp[ée]cialit[ée]|formation)",
        r"quel(?:le)?\s+(?:fili[èe]re|[ée]tablissement|institution|programme|sp[ée]cialit[ée]|cycle|formation)\s+(?:tu\s+as\s+en\s+t[êe]te|t'int[ée]resse|vous\s+(?:souhaitez|visez|choisissez))",
        r"j'ai\s+besoin\s+de\s+(?:plus\s+d'informations|savoir\s+exactement)",
        r"(?:choisir|pr[ée]ciser)\s+(?:entre\s+)?(?:l')?iit\b.{0,20}\bou\b.{0,20}\b(?:l')?isb\b|\biit\b.{0,10}\bou\b.{0,10}\bisb\s*\?",
        r"أرجو\s+تحديد|هل\s+تقصد|أي\s+(?:معهد|شعبة|اختصاص|مؤسسة|برنامج)|يرجى\s+توضيح",
        r"ما\s+الذي\s+تقصده|شوّ\s+تقصد\s+بالظبط",
        r"tnajem\s+tfasser|chniya\s+el\s+fili[èe]re|el\s+iit\s+walla\s+el\s+isb",
    )
]

MODEL_UNAVAILABLE_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in (
        r"je\s+n'ai\s+pas\s+acc[èe]s",
        r"je\s+ne\s+dispose\s+pas\s+d[e'u]",
        r"ne\s+peux\s+pas\s+te\s+donner\s+d'informations\s+pr[ée]cises",
        r"n'ai\s+pas\s+d'informations?\s+(?:officielles?|pr[ée]cises?|actualis[ée]es?|sur)",
        r"pas\s+d'information\s+(?:officielle|v[ée]rifiable|disponible)",
        r"information\s+(?:n'est\s+pas\s+disponible|manquante|non\s+disponible)",
        r"impossible\s+de\s+(?:v[ée]rifier|confirmer|fournir)",
        r"(?:conseille\s+de\s+)?contacter\s+directement\s+l'(?:[ée]tablissement|iit|isb|administration)",
        r"v[ée]rifier\s+les\s+(?:exigences\s+sp[ée]cifiques|modalit[ée]s).{0,35}(?:site\s+web|administration)",
        r"ne\s+peux\s+pas\s+(?:donner|confirmer|garantir)\s+(?:de\s+date|la\s+date|le\s+tarif|la\s+liste)",
        r"محدش\s+عندو\s+معلومة\s+دقيقة",
        r"ما\s+عنديش\s+معلومة|ما\s+عندي\s+معلومات|لا\s+أملك\s+معلومات|لا\s+تتوفر\s+لدي|غير\s+متوفر(?:ة)?",
        r"الموقع\s+الرسمي\s+هو\s+المصدر\s+الوحيد|تواصل\s+معهم\s+مباشرة|التواصل\s+مع\s+إدارة\s+المعهد",
        r"ma3andich\s+ma3loum|ma\s+famech\s+ma3loum|ma\s+fi\s+info\s+officielle",
    )
]


@dataclass(frozen=True)
class FallbackThresholdConfig:
    """Explicitly configurable multi-signal thresholds for calibration & testing."""

    name: str = "calibrated_sa34"
    # Pre-generation noise guard only blocks extreme non-linguistic garbage,
    # never Tunisian/Arabizi utterances containing coherent syllable structure.
    pre_noise_threshold: float = 0.70
    pre_coherence_max: float = 0.25
    dialect_protection_min_coherence: float = 0.40
    # Post-generation routing combines input structural evidence + LLM signals.
    post_noise_threshold: float = 0.55
    post_coherence_max: float = 0.45
    post_clarify_max_coherence_tokens: int = 12


STRICT_LEXICAL_BASELINE = FallbackThresholdConfig(
    name="lexical_naive_uncalibrated",
    pre_noise_threshold=0.25,
    pre_coherence_max=0.60,
    dialect_protection_min_coherence=0.90,
    post_noise_threshold=0.35,
    post_coherence_max=0.65,
)

CALIBRATED_SA34_CONFIG = FallbackThresholdConfig()


def _is_plausible_natural_token(token: str) -> bool:
    """Check morphological plausibility across AR, FR, and Arabizi without requiring dictionary membership."""
    clean = token.strip("'").lower()
    if not clean:
        return False
    if REPEAT_CHAR_RE.search(clean) or ALT_AR_GIBBERISH_RE.match(clean):
        return False

    has_ar = bool(ARABIC_RE.search(clean))
    has_lat = bool(re.search(r"[a-zA-Z]", clean))

    if has_ar and not has_lat:
        ar_only = "".join(ARABIC_RE.findall(clean))
        return len(ar_only) >= 2 or ar_only in {"و", "ف", "ب", "ل", "م"}

    if clean.isdigit():
        # Pure long unrelated numbers without context look suspicious unless realistic years/grades
        val = int(clean)
        return (len(clean) == 4 and 2020 <= val <= 2035) or val <= 200 or clean in {"2", "3"}

    if ARABIZI_MIXED_RE.match(clean):
        return bool(LATIN_VOWEL_RE.search(clean)) or len(clean) >= 3

    if has_lat:
        if len(clean) == 1:
            return clean in {"w", "y", "a", "à", "b", "u"}
        if len(clean) <= 3:
            return bool(LATIN_VOWEL_RE.search(clean)) or clean in {"fel", "bin", "bac", "iit", "isb", "pfe", "kif", "mn", "wlh"}
        return bool(LATIN_VOWEL_RE.search(clean))

    return False


def _is_structural_noise_token(token: str) -> bool:
    """Detect objective non-linguistic noise (repeated letters, random consonant mash, mixed garbage digits)."""
    clean = token.strip("'").lower()
    if not clean:
        return False
    if REPEAT_CHAR_RE.search(clean) or ALT_AR_GIBBERISH_RE.match(clean):
        return True
    if clean.isdigit() and len(clean) >= 3 and int(clean) > 200 and not (2020 <= int(clean) <= 2035):
        return True
    if re.search(r"[a-zA-Z]", clean) and not ARABIZI_MIXED_RE.match(clean):
        if len(clean) >= 3 and not LATIN_VOWEL_RE.search(clean) and clean not in {"bac", "iit", "isb", "pfe"}:
            return True
    return False


def analyze_input_signals(text: str) -> Dict[str, Any]:
    """Extract measurable structural, lexical, dialectal, and ambiguity signals from input text."""
    cleaned = (text or "").strip()
    if not cleaned:
        return {
            "is_empty": True,
            "token_count": 0,
            "known_cue_hits": 0,
            "grounded_topic_hits": 0,
            "coherent_word_ratio": 0.0,
            "noise_anomaly_ratio": 1.0,
            "dialect_presence_flag": False,
            "under_specified_deictic": False,
        }

    tokens = TOKEN_RE.findall(cleaned)
    lowered_tokens = [t.lower().strip("'") for t in tokens if t.strip("'")]
    token_count = len(lowered_tokens)
    if token_count == 0:
        return {
            "is_empty": False,
            "token_count": 0,
            "known_cue_hits": 0,
            "grounded_topic_hits": 0,
            "coherent_word_ratio": 0.0,
            "noise_anomaly_ratio": 1.0,
            "dialect_presence_flag": False,
            "under_specified_deictic": False,
        }

    known_hits = sum(1 for t in lowered_tokens if t in ALL_KNOWN_CUES or any(c in t for c in ("iit", "isb", "sfax")))
    topic_hits = sum(
        1
        for t in lowered_tokens
        if t in GROUNDED_TOPIC_TERMS or any(term in t for term in ("inscription", "admission", "prepa", "ingenieur", "licence", "إجازة", "تسجيل", "وثائق"))
    )

    coherent_tokens = sum(1 for t in lowered_tokens if _is_plausible_natural_token(t))
    noise_tokens = sum(1 for t in lowered_tokens if _is_structural_noise_token(t))

    dialect_hits = sum(
        1
        for t in lowered_tokens
        if t in (DERJA_AR_MARKERS | SA34_ARABIC_DIALECT_EXTRA | ARABIZI_LEXICON | SA34_ARABIZI_EXTRA)
        or bool(ARABIZI_MIXED_RE.match(t))
    )

    has_deictic = bool(AMBIGUOUS_DEICTIC_RE.search(cleaned))
    under_specified_deictic = has_deictic and topic_hits == 0

    return {
        "is_empty": False,
        "token_count": token_count,
        "known_cue_hits": known_hits,
        "grounded_topic_hits": topic_hits,
        "coherent_word_ratio": round(coherent_tokens / token_count, 3),
        "noise_anomaly_ratio": round(noise_tokens / token_count, 3),
        "dialect_presence_flag": dialect_hits > 0,
        "under_specified_deictic": under_specified_deictic,
    }


def analyze_response_signals(response_text: str) -> Dict[str, Any]:
    """Extract behavioral indicators from the LLM output without relying on RAG."""
    cleaned = re.sub(r"[*_`]+", "", (response_text or "")).strip()
    if not cleaned:
        return {
            "empty_response": True,
            "asks_for_reformulation": False,
            "asks_for_clarification": False,
            "signals_unavailable_official": False,
        }

    asks_reform = any(p.search(cleaned) for p in MODEL_REFORMULATION_PATTERNS)
    asks_clarify = any(p.search(cleaned) for p in MODEL_CLARIFY_PATTERNS)
    signals_unavail = any(p.search(cleaned) for p in MODEL_UNAVAILABLE_PATTERNS)

    return {
        "empty_response": False,
        "asks_for_reformulation": asks_reform,
        "asks_for_clarification": asks_clarify,
        "signals_unavailable_official": signals_unavail,
    }


def decide_fallback_state(
    query: str,
    model_response: Optional[str] = None,
    *,
    config: FallbackThresholdConfig = CALIBRATED_SA34_CONFIG,
    wrong_context: bool = False,
    repetition_loop: bool = False,
) -> Dict[str, Any]:
    """Classify interaction state across the 4 SA-34 states using multi-signal criteria."""
    in_sig = analyze_input_signals(query)

    # Stage 1: Extreme non-linguistic input check (never triggers solely on dialect/Arabizi)
    if in_sig["is_empty"] or in_sig["token_count"] == 0:
        return {
            "state": STATE_FALLBACK_REFORMULATE,
            "pre_fallback_triggered": True,
            "fallback_message": FALLBACK_REFORMULATION_MESSAGE,
            "reason": "empty_or_symbol_only_input",
            "input_signals": in_sig,
            "response_signals": None,
        }

    dialect_protected = (
        in_sig["dialect_presence_flag"]
        and in_sig["coherent_word_ratio"] >= config.dialect_protection_min_coherence
    )

    pre_noise_hit = (
        not dialect_protected
        and in_sig["noise_anomaly_ratio"] >= config.pre_noise_threshold
        and in_sig["coherent_word_ratio"] <= config.pre_coherence_max
        and in_sig["known_cue_hits"] <= 1
    )

    if model_response is None:
        if pre_noise_hit:
            return {
                "state": STATE_FALLBACK_REFORMULATE,
                "pre_fallback_triggered": True,
                "fallback_message": FALLBACK_REFORMULATION_MESSAGE,
                "reason": "corroborated_structural_noise_pre_screen",
                "input_signals": in_sig,
                "response_signals": None,
            }
        if in_sig["under_specified_deictic"] and in_sig["token_count"] <= config.post_clarify_max_coherence_tokens:
            return {
                "state": STATE_CLARIFY,
                "pre_fallback_triggered": False,
                "fallback_message": None,
                "reason": "underspecified_deictic_without_domain_target",
                "input_signals": in_sig,
                "response_signals": None,
            }
        return {
            "state": STATE_UNDERSTOOD,
            "pre_fallback_triggered": False,
            "fallback_message": None,
            "reason": "dialect_or_query_accepted_for_llm",
            "input_signals": in_sig,
            "response_signals": None,
        }

    # Stage 2: Combined input + Gemma 2 9B response evaluation
    resp_sig = analyze_response_signals(model_response)

    post_noise_corroborated = (
        not dialect_protected
        and in_sig["noise_anomaly_ratio"] >= config.post_noise_threshold
        and in_sig["coherent_word_ratio"] <= config.post_coherence_max
        and in_sig["known_cue_hits"] <= 1
        and (
            resp_sig["asks_for_reformulation"]
            or resp_sig["asks_for_clarification"]
            or resp_sig["signals_unavailable_official"]
            or any(tok in model_response.lower() for tok in ("?", "ma'na", "7a9a"))
        )
    )

    if pre_noise_hit or resp_sig["asks_for_reformulation"] or post_noise_corroborated:
        return {
            "state": STATE_FALLBACK_REFORMULATE,
            "pre_fallback_triggered": pre_noise_hit,
            "fallback_message": FALLBACK_REFORMULATION_MESSAGE,
            "reason": (
                "corroborated_structural_noise"
                if pre_noise_hit or post_noise_corroborated
                else "model_requested_reformulation"
            ),
            "input_signals": in_sig,
            "response_signals": resp_sig,
        }

    # Only assign clarify when the model response itself genuinely asks for clarification
    # (never mask a model comprehension failure with an input-only deictic heuristic).
    if resp_sig["asks_for_clarification"] and not resp_sig["signals_unavailable_official"]:
        return {
            "state": STATE_CLARIFY,
            "pre_fallback_triggered": False,
            "fallback_message": None,
            "reason": (
                "ambiguous_query_model_requested_clarification"
                if in_sig["under_specified_deictic"]
                else "model_requested_clarification"
            ),
            "input_signals": in_sig,
            "response_signals": resp_sig,
        }

    if resp_sig["signals_unavailable_official"]:
        return {
            "state": STATE_ABSTAIN_UNAVAILABLE,
            "pre_fallback_triggered": False,
            "fallback_message": None,
            "reason": "official_info_unavailable_without_docs",
            "input_signals": in_sig,
            "response_signals": resp_sig,
        }

    return {
        "state": STATE_UNDERSTOOD,
        "pre_fallback_triggered": False,
        "fallback_message": None,
        "reason": "intent_processed" if not (wrong_context or repetition_loop) else "processed_with_model_quality_issue",
        "input_signals": in_sig,
        "response_signals": resp_sig,
    }


def get_backend_integration_points() -> Dict[str, str]:
    """Document exact Sprint 2 integration hooks without modifying Sprint 2 files."""
    return {
        "pre_screen_hook": (
            "Avant appel RAG/LLM dans le futur orchestrateur ou `backend/api/routes/chat.py` : "
            "`decide_fallback_state(user_message)` écarte uniquement le bruit non linguistique (`fallback_reformulate`) "
            "sans jamais bloquer l'arabe tunisien, l'Arabizi ni le mélange FR/tunisien."
        ),
        "llm_generation_hook": (
            "Dans le futur `backend/services/llm_service.py` (Sprint 2) appelé par `answer_service.py` : "
            "si `state == 'clarify'`, renvoyer une demande de précision ciblée avant de fixer les filtres `institution_id`/`program` ; "
            "si `state == 'abstain_unavailable'`, conserver `AnswerResponse.refused = True`."
        ),
        "memory_context_hook": (
            "Dans `backend/services/session_memory_service.py` : conserver la langue/variante détectée et les entités de session "
            "sur les tours précédents pour résoudre les ellipses multi-tours (`'w fel ISB?'`)."
        ),
    }
