"""Normalisation multilingue des requêtes (SA-51).

Trois couches, appliquées sans jamais détruire les termes originaux :
1. Arabizi : substitution des chiffres dans les tokens mixtes uniquement
   ("9addech" -> "قaddech"), les nombres réels ("3500", "2027") sont préservés.
2. Lexique derja/arabe -> alias canoniques FR/EN ("mta3" supprimé,
   "janvier"/"جانفي" réconciliés, "soum" -> frais/tarif/...) : la requête est
   comprise (intention + entités), pas traduite mot à mot.
3. Entités : codes d'institutions, programmes, années et montants extraits
   pour l'orchestration (YE/ML) et le filtrage.
"""

import re
import unicodedata
from typing import Dict, List, Tuple

# Convention tunisienne : 9 = qaf (9addech = قدّاش), 8 = qaf également.
ARABIZI_MAP = {"2": "أ", "3": "ع", "4": "ه", "5": "خ", "6": "ط", "7": "ح", "8": "ق", "9": "ق"}

PRICE_ALIASES = ("combien", "frais", "tarif", "montant", "prix", "fee", "tuition", "scolarité")
DERJA_ALIASES: Dict[str, Tuple[str, ...]] = {
    "9addech": PRICE_ALIASES,
    "addech": PRICE_ALIASES,
    "3addech": PRICE_ALIASES,
    "قداش": PRICE_ALIASES,
    "chhal": PRICE_ALIASES,
    "soum": PRICE_ALIASES,
    "ma3loum": PRICE_ALIASES,
    "mon7a": ("boursiers", "promotion", "bourse"),
    "منحة": ("boursiers", "promotion", "bourse"),
    "tuition": ("frais", "scolarité"),
    "fees": ("frais", "tarif"),
    "win": ("où", "campus", "localisation"),
    "وين": ("où", "campus", "localisation"),
    "imta": ("quand", "date", "début", "commence"),
    "متى": ("quand", "date", "début", "commence"),
    "tebda": ("commence", "début"),
    "تبدأ": ("commence", "début"),
    "kifeh": ("comment", "procédure", "inscription"),
    "كيفاش": ("comment", "procédure", "inscription"),
    "chnou": ("quel", "quelle", "conditions"),
    "chnoua": ("quel", "quelle", "conditions"),
    "شنو": ("quel", "quelle", "conditions"),
    "nsajel": ("inscription", "registration", "dépôt"),
    "tsjil": ("inscription", "registration", "dépôt"),
    "تسجيل": ("inscription", "registration", "dépôt"),
    "imtihan": ("examens", "examen", "session"),
    "imtihanet": ("examens", "examen", "session"),
    "امتحان": ("examens", "examen", "session"),
    "امتحانات": ("examens", "examen", "session"),
    "chourout": ("conditions", "admission"),
    "chourta": ("conditions", "admission"),
    "شروط": ("conditions", "admission"),
    "9oboul": ("admission", "conditions"),
    "قبول": ("admission", "conditions"),
    "bac": ("baccalauréat",),
    "باك": ("baccalauréat",),
    "معدل": ("moyenne",),
    "جانفي": ("janvier",),
    "فيفري": ("février",),
    "مارس": ("mars",),
    "أفريل": ("avril",),
    "ماي": ("mai",),
    "جوان": ("juin",),
    "جويلية": ("juillet",),
    "أوت": ("août",),
}

# Mots outils derja/arabe/anglais sans valeur discriminante ("mtaع" = "mta3"
# après conversion arabizi).
DERJA_DROP = {"mta3", "mtaع", "mta3a", "متاع", "el", "fel", "fil", "rouhi", "najem", "how", "much"}

STOPWORDS = frozenset(
    """le la les de des du un une et en pour sur au aux the of and to in a an
    في من على الى إلى ما هل هي هو التي الذي مع عن""".split()
    + list(DERJA_DROP)
)

_TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)
_MIXED_TOKEN_RE = re.compile(r"(?=[\w]*[a-zA-Z])(?=[\w]*[2-9])")

ENTITY_PATTERNS: Dict[str, str] = {
    "institutions": r"\b(IIT|ISB)\b",
    "programs": r"\b(GLID|PREPA)\b|cycle\s+(ingénieur|préparatoire)|licence\s+(informatique|finance|gestion)",
    "years": r"\b20\d{2}(?:/20\d{2})?\b",
    "amounts": r"\b\d+(?:[.,]\d+)?\s*(?:TND|DT|دينار)\b",
}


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


def _normalized_lexicon() -> Dict[str, Tuple[str, ...]]:
    # Les clés arabizi ("9addech") sont converties par normalize_text avant
    # comparaison : le lexique doit contenir la forme convertie ("قaddech").
    lexicon: Dict[str, Tuple[str, ...]] = {}
    for key, aliases in DERJA_ALIASES.items():
        lexicon[normalize_text(key)] = aliases
        lexicon.setdefault(key, aliases)
    return lexicon


NORMALIZED_DERJA_ALIASES = _normalized_lexicon()


def query_aliases(text: str) -> List[str]:
    """Alias canoniques des tokens derja/arabizi/arabe de la requête."""
    aliases: List[str] = []
    for token in normalize_text(text).split():
        for alias in NORMALIZED_DERJA_ALIASES.get(token, ()):
            if alias not in aliases:
                aliases.append(alias)
    return aliases


def expand_for_retrieval(text: str) -> str:
    """Termes originaux normalisés + alias : préserve la formulation d'origine."""
    normalized = normalize_text(text)
    aliases = query_aliases(text)
    return f"{normalized} {' '.join(aliases)}".strip()


def tokenize(text: str) -> List[str]:
    return [
        token
        for token in _TOKEN_RE.findall(normalize_text(text))
        if len(token) > 1 and token not in STOPWORDS
    ]


def extract_entities(text: str) -> Dict[str, List[str]]:
    entities = {}
    for name, pattern in ENTITY_PATTERNS.items():
        found = []
        for match in re.finditer(pattern, text, re.IGNORECASE | re.UNICODE):
            value = match.group(0).strip().upper() if name in ("institutions", "programs") else match.group(0).strip()
            if value and value not in found:
                found.append(value)
        entities[name] = found
    return entities
