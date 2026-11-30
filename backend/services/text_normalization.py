"""Normalisation multilingue des requêtes (SA-51).

Normalisation Arabizi volontairement légère : substitution des chiffres
Arabizi par leur lettre arabe uniquement dans les tokens mixtes
(ex. "9addech" -> "قaddech"), afin de préserver les nombres réels
("3500", "2027") qui portent l'information tarifaire. Une translittération
complète (TArC/TTK) est une amélioration future documentée.
"""

import re
import unicodedata

# Convention tunisienne : 9 = qaf (9addech = قدّاش), 8 = qaf également.
ARABIZI_MAP = {"2": "أ", "3": "ع", "4": "ه", "5": "خ", "6": "ط", "7": "ح", "8": "ق", "9": "ق"}

STOPWORDS = frozenset(
    """le la les de des du un une et en pour sur au aux the of and to in a an
    في من على الى إلى ما هل هي هو التي الذي مع عن""".split()
)

_TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)
_MIXED_TOKEN_RE = re.compile(r"(?=[\w]*[a-zA-Z])(?=[\w]*[2-9])")


def normalize_arabizi(text: str) -> str:
    def _map_token(token: str) -> str:
        if not _MIXED_TOKEN_RE.match(token):
            return token
        for digit, letter in ARABIZI_MAP.items():
            token = token.replace(digit, letter)
        return token

    return " ".join(_map_token(token) for token in text.split())


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = normalize_arabizi(text)
    text = text.lower()
    return re.sub(r"\s+", " ", text).strip()


def tokenize(text: str) -> list:
    return [
        token
        for token in _TOKEN_RE.findall(normalize_text(text))
        if len(token) > 1 and token not in STOPWORDS
    ]
