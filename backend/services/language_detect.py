"""Détection de langue des requêtes (support SA-52 multilingue).

Sans LLM : règles déterministes (écritures + marqueurs lexicaux + arabizi).
Le RAG répond dans la langue détectée : le gabarit (introduction, sources,
refus) est localisé, les extraits restent verbatim (groundedness oblige).
"""

import re
from typing import Dict

LANG_FR = "fr"
LANG_AR = "ar"
LANG_EN = "en"
LANG_ZH = "zh"

_ARABIZI_TOKEN = re.compile(r"\b[a-z]*[23579][a-z]*\b")
_DERJA_MARKER = re.compile(
    r"\b(chnowa|chnowa|barcha|9addech|3addech|mta3|mta|kifash|win|ghali|s7i7|bech|ya3ti)\b"
)
_EN_MARKERS = {
    "how", "what", "when", "where", "who", "why", "which", "the", "is", "are",
    "much", "many", "for", "with", "and", "tuition", "fee", "fees", "please",
}


def detect_language(text: str) -> str:
    if any("一" <= ch <= "鿿" for ch in text):
        return LANG_ZH
    if any("؀" <= ch <= "ۿ" for ch in text):
        return LANG_AR
    lowered = text.lower()
    if _ARABIZI_TOKEN.search(lowered) and _DERJA_MARKER.search(lowered):
        return LANG_AR
    tokens = set(re.findall(r"[a-z]+", lowered))
    if len(tokens & _EN_MARKERS) >= 2:
        return LANG_EN
    return LANG_FR


TEMPLATES: Dict[str, Dict[str, str]] = {
    LANG_FR: {
        "intro": "D'après les documents officiels :",
        "sources": "Sources :",
        "refusal": (
            "Je n'ai pas trouvé d'information fiable dans les documents officiels pour "
            "cette question. Je préfère ne pas répondre sans source vérifiable."
        ),
    },
    LANG_AR: {
        "intro": "وفقًا للوثائق الرسمية:",
        "sources": "المصادر:",
        "refusal": (
            "لم أجد معلومات موثوقة في الوثائق الرسمية لهذا السؤال. "
            "أفضّل عدم الإجابة بدون مصدر يمكن التحقق منه."
        ),
    },
    LANG_EN: {
        "intro": "According to the official documents:",
        "sources": "Sources:",
        "refusal": (
            "I could not find reliable information in the official documents for this "
            "question. I prefer not to answer without a verifiable source."
        ),
    },
    LANG_ZH: {
        "intro": "根据官方文件：",
        "sources": "来源：",
        "refusal": "我在官方文件中未找到该问题的可靠信息。没有可核实的来源时，我选择不回答。",
    },
}
