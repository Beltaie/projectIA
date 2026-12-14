"""Outils métier de l'agent (SA-65 catalogue + SA-66 orientation personnalisée)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from models.catalog import Institution, Program, TuitionFee
from schemas.agent import CandidateProfileInput
from services.agent_messages import msg


def _resolve_programs(
    db: Session,
    *,
    program_codes: Optional[List[str]] = None,
    institution_codes: Optional[List[str]] = None,
    institution_id: Optional[int] = None,
    track: Optional[str] = None,
    language: Optional[str] = None,
) -> List[Program]:
    stmt = (
        select(Program)
        .join(Institution)
        .options(
            selectinload(Program.institution),
            selectinload(Program.admission_conditions),
            selectinload(Program.tuition_fees).selectinload(TuitionFee.promotions),
            selectinload(Program.deadlines),
        )
        .where(Program.is_active.is_(True))
    )
    if institution_id is not None:
        stmt = stmt.where(Program.institution_id == institution_id)
    elif institution_codes:
        stmt = stmt.where(Institution.code.in_([c.upper() for c in institution_codes]))
    if program_codes:
        stmt = stmt.where(Program.code.in_([c.upper() for c in program_codes]))
    if track:
        stmt = stmt.where(Program.track == track.upper())
    if language:
        stmt = stmt.where(Program.language_of_instruction == language.upper())

    return list(db.scalars(stmt.order_by(Program.id)).all())


def tool_catalog_programs(
    db: Session,
    *,
    program_codes: Optional[List[str]] = None,
    institution_codes: Optional[List[str]] = None,
    institution_id: Optional[int] = None,
) -> Dict[str, Any]:
    programs = _resolve_programs(
        db,
        program_codes=program_codes,
        institution_codes=institution_codes,
        institution_id=institution_id,
    )
    if not programs and program_codes:
        programs = _resolve_programs(db, institution_codes=institution_codes, institution_id=institution_id)

    items = [
        {
            "id": p.id,
            "code": p.code,
            "name_fr": p.name_fr,
            "institution_code": p.institution.code,
            "track": p.track,
            "duration_years": p.duration_years,
            "language": p.language_of_instruction,
            "description_fr": p.description_fr,
        }
        for p in programs
    ]
    return {"programs": items}


def tool_catalog_fees(
    db: Session,
    *,
    program_codes: Optional[List[str]] = None,
    institution_codes: Optional[List[str]] = None,
    institution_id: Optional[int] = None,
    years: Optional[List[str]] = None,
) -> Dict[str, Any]:
    programs = _resolve_programs(
        db,
        program_codes=program_codes,
        institution_codes=institution_codes,
        institution_id=institution_id,
    )
    rows: List[Dict[str, Any]] = []
    target_years = set(years or [])
    for p in programs:
        for fee in p.tuition_fees:
            if target_years and not any(y in fee.academic_year for y in target_years):
                continue
            promos = [
                {
                    "title": pr.title,
                    "discount_type": pr.discount_type,
                    "discount_value": float(pr.discount_value),
                    "condition_fr": pr.condition_fr,
                }
                for pr in fee.promotions
            ]
            rows.append(
                {
                    "program_id": p.id,
                    "program_code": p.code,
                    "program_name": p.name_fr,
                    "institution_code": p.institution.code,
                    "academic_year": fee.academic_year,
                    "fee_type": fee.fee_type,
                    "amount": float(fee.amount),
                    "currency": fee.currency,
                    "source": fee.source,
                    "promotions": promos,
                }
            )
    return {"fees": rows}


def tool_catalog_conditions(
    db: Session,
    *,
    program_codes: Optional[List[str]] = None,
    institution_codes: Optional[List[str]] = None,
    institution_id: Optional[int] = None,
) -> Dict[str, Any]:
    programs = _resolve_programs(
        db,
        program_codes=program_codes,
        institution_codes=institution_codes,
        institution_id=institution_id,
    )
    rows: List[Dict[str, Any]] = []
    for p in programs:
        for cond in p.admission_conditions:
            rows.append(
                {
                    "program_id": p.id,
                    "program_code": p.code,
                    "program_name": p.name_fr,
                    "institution_code": p.institution.code,
                    "academic_year": cond.academic_year,
                    "required_diploma": cond.required_diploma,
                    "condition_fr": cond.condition_fr,
                    "source": cond.source,
                }
            )
    return {"conditions": rows}


def tool_catalog_deadlines(
    db: Session,
    *,
    program_codes: Optional[List[str]] = None,
    institution_codes: Optional[List[str]] = None,
    institution_id: Optional[int] = None,
) -> Dict[str, Any]:
    programs = _resolve_programs(
        db,
        program_codes=program_codes,
        institution_codes=institution_codes,
        institution_id=institution_id,
    )
    rows: List[Dict[str, Any]] = []
    for p in programs:
        for dl in p.deadlines:
            rows.append(
                {
                    "program_id": p.id,
                    "program_code": p.code,
                    "program_name": p.name_fr,
                    "institution_code": p.institution.code,
                    "academic_year": dl.academic_year,
                    "deadline_type": dl.deadline_type,
                    "deadline_date": dl.deadline_date.isoformat() if dl.deadline_date else None,
                    "notes": dl.notes,
                    "source": dl.source,
                }
            )
    return {"deadlines": rows}


# ---------------------------------------------------------------------------
# Text matching helpers (shared with the orchestrator)
# ---------------------------------------------------------------------------


def normalize_for_matching(text: str) -> str:
    """Lowercase, strip accents/diacritics and turn punctuation into spaces.

    Keeps digits, '.', ',' and '/' so grades (14,5/20) and amounts still parse.
    All keyword patterns are written in this normalized form and use word boundaries,
    so 'j'ai' no longer matches 'ai' and 'devenir' no longer matches 'dev'.
    """
    decomposed = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.replace("ـ", "")  # Arabic tatweel
    return re.sub(r"[^\w./,]+", " ", stripped).strip()


def matches_any(patterns: List[str], text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def active_program_codes(db: Session) -> List[str]:
    return [c for c in db.scalars(select(Program.code).where(Program.is_active.is_(True))).all() if c]


def find_program_codes(db: Session, query: str, entity_codes: Optional[List[str]] = None) -> List[str]:
    """Program codes really present in the catalog and mentioned in the query.

    `extract_entities` only knows GLID/PREPA and can return labels such as
    'CYCLE INGÉNIEUR' that are not codes; the catalog is the source of truth.
    """
    codes = active_program_codes(db)
    by_upper = {c.upper(): c for c in codes}
    found: List[str] = []
    for value in entity_codes or []:
        code = by_upper.get(value.upper())
        if code and code not in found:
            found.append(code)
    normalized = normalize_for_matching(query)
    # Full program names ('Licence en Informatique') also identify a program.
    for code, name in db.execute(select(Program.code, Program.name_fr).where(Program.is_active.is_(True))).all():
        if code and name and code not in found and normalize_for_matching(name) in normalized:
            found.append(code)
    for code in codes:
        # Codes such as 'LIC-INFO-FR' are normalized like the query ('lic info fr').
        if code not in found and re.search(rf"\b{re.escape(normalize_for_matching(code))}\b", normalized):
            found.append(code)
    return found


def latest_academic_year(program: Program) -> Optional[str]:
    years = [f.academic_year for f in program.tuition_fees] + [d.academic_year for d in program.deadlines]
    years += [c.academic_year for c in program.admission_conditions]
    return max(years) if years else None


# ---------------------------------------------------------------------------
# Candidate profile extraction (SA-66)
# ---------------------------------------------------------------------------

# (pattern on normalized text, rank, canonical label)
_DIPLOMA_LEVELS: List[Tuple[str, int, str]] = [
    (r"\b(bac|baccalaureat|باك|باكالوريا|بكالوريا)\b", 1, "Baccalauréat"),
    (r"\b(prepa|preparatoire|cycle preparatoire|تحضيري\w*)\b", 2, "Cycle Préparatoire"),
    (r"\b(licence|bachelor|اجازة|الاجازة)\b", 3, "Licence"),
    (r"\b(master|mastere|ماجستير)\b", 4, "Master"),
]

# Context meaning "I hold this diploma" (vs "I want this diploma").
_HOLDER_PREFIX = r"\b(j ai|jai|titulaire|diplome|obtenu|i have|i hold|i got|عندي|لدي|3andi|andi)\b\s+(\w+\s+){0,3}"
_GOAL_PREFIX = r"\b(obtenir|faire|preparer|suivre|poursuivre|veux|voudrais|vise|want|aim|pursue|نحب|اريد)\b\s+(\w+\s+){0,3}"

# (canonical label, detection pattern on normalized text, keywords to match against programs)
_DOMAINS: List[Tuple[str, str, List[str]]] = [
    (
        "Informatique & Génie Logiciel",
        r"\b(informatique|info|programmation|coder|code|developpement|developpeur|dev|ia|intelligence artificielle"
        r"|artificial intelligence|software|logiciel|data|donnees|cyber\w*|reseaux|computer|glid|اعلامية|برمجة)\b",
        ["informatique", "logiciel", "software", "data", "ia", "developpement", "decisionnel", "computer"],
    ),
    (
        "Gestion, Finance & Business",
        r"\b(finance|financier|gestion|business|management|marketing|comptabilite|commerce|economie|مالية|تصرف)\b",
        ["finance", "gestion", "business", "management", "marketing", "comptab", "commerce"],
    ),
    (
        "Ingénierie & Sciences Appliquées",
        r"\b(mecanique|genie civil|civil|electrique|electronique|industriel\w*|industrie|ingenierie|هندسة)\b",
        ["mecanique", "civil", "electrique", "electronique", "industriel", "ingenierie"],
    ),
    ("Santé & Médecine", r"\b(medecin\w*|sante|pharmac\w*|infirmi\w*|biologie|طب)\b", ["medecine", "sante", "pharmac", "biolog"]),
    ("Droit & Sciences Juridiques", r"\b(droit|avocat|juridique|juriste|قانون)\b", ["droit", "juridique"]),
    ("Design & Architecture", r"\b(design|designer|architecture|architecte|graphisme)\b", ["design", "architecture", "graphi"]),
]

_PROFILE_FIELDS = ("diplome", "niveau", "moyenne", "domaine", "objectifs", "budget_annuel", "langue_formation", "institution_code")


def _parse_number(raw: str) -> float:
    raw = raw.strip().replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):  # 5.000 -> 5000
        raw = raw.replace(".", "")
    return float(raw.replace(",", "."))


def diploma_rank(text: Optional[str]) -> Optional[int]:
    """Highest diploma level mentioned in a diploma field (e.g. 'Licence Informatique' -> 3)."""
    if not text:
        return None
    norm = normalize_for_matching(text)
    ranks = [rank for pattern, rank, _ in _DIPLOMA_LEVELS if re.search(pattern, norm)]
    return max(ranks) if ranks else None


def _required_min_rank(required: str) -> Optional[int]:
    """Lowest accepted level in a requirement such as 'Cycle Préparatoire ou Licence Informatique'."""
    norm = normalize_for_matching(required)
    ranks = [rank for pattern, rank, _ in _DIPLOMA_LEVELS if re.search(pattern, norm)]
    return min(ranks) if ranks else None


def _detect_domain(norm: str) -> Optional[str]:
    for label, pattern, _ in _DOMAINS:
        if re.search(pattern, norm):
            return label
    return None


def _domain_keywords(domain: str) -> List[str]:
    norm = normalize_for_matching(domain)
    for label, pattern, keywords in _DOMAINS:
        if label == domain or re.search(pattern, norm):
            return keywords
    return [t for t in norm.split() if len(t) > 3]


def parse_profile_from_text(query: str) -> CandidateProfileInput:
    """Extract only the profile hints actually present in one message."""
    profile = CandidateProfileInput()
    lower = query.lower()
    norm = normalize_for_matching(query)

    # Diploma held. 'bac' is always a held diploma; licence/master only with a holder context.
    held: List[Tuple[int, str]] = []
    bac_plus = re.search(r"\bbac\s*\+\s*(\d)", lower)
    if bac_plus:
        level = int(bac_plus.group(1))
        held.append((4, "Master") if level >= 5 else (3, "Licence") if level >= 3 else (1, "Baccalauréat"))
    for pattern, rank, label in _DIPLOMA_LEVELS:
        if rank <= 2 and re.search(pattern, norm):
            held.append((rank, label))
        elif rank > 2 and re.search(_HOLDER_PREFIX + pattern.removeprefix(r"\b"), norm):
            held.append((rank, label))
    if held:
        profile.diplome = max(held)[1]

    m = re.search(r"\b(?:moyenne|moy|gpa|note|average|معدل|ma3dal)\b\s*(?:de|of|est|is|:|=)?\s*(\d{1,2}(?:[.,]\d{1,2})?)", lower)
    if not m:
        m = re.search(r"\b(\d{1,2}(?:[.,]\d{1,2})?)\s*/\s*20\b", lower)
    if m:
        value = float(m.group(1).replace(",", "."))
        if 0 <= value <= 20:
            profile.moyenne = value
            profile.niveau = f"Moyenne {value}/20"
    if profile.niveau is None:
        lvl = re.search(r"\b(terminale|l[123]|m[12])\b", norm)
        if lvl:
            profile.niveau = lvl.group(1).upper() if lvl.group(1) != "terminale" else "Terminale"
        elif bac_plus:
            profile.niveau = f"Bac+{bac_plus.group(1)}"

    profile.domaine = _detect_domain(norm)

    if re.search(r"\b(ingenieur|engineer|engineering|مهندس)\b", norm):
        profile.objectifs = "Devenir ingénieur"
    elif re.search(_GOAL_PREFIX + r"(master|mastere)\b", norm):
        profile.objectifs = "Poursuivre en master"
    elif re.search(_GOAL_PREFIX + r"(licence|bachelor)\b", norm):
        profile.objectifs = "Obtenir une licence"
    else:
        become = re.search(r"\b(?:devenir|become|nwali)\s+(?:un |une |a |an )?(\w{3,})", norm)
        if become:
            profile.objectifs = f"Devenir {become.group(1)}"
        elif re.search(r"\b(travailler|carriere|emploi|metier|job|work|career)\b", norm):
            profile.objectifs = "Insertion professionnelle"

    number = r"(\d{1,3}(?:[ .]\d{3})+|\d{3,6})(?:[.,]\d+)?"
    b = re.search(rf"\b(?:budget)\b\s*(?:de|of|:|=|max|maximum)?\s*{number}", lower)
    if not b:
        b = re.search(rf"{number}\s*(?:tnd|dt|dinars?|د\.?ت|دينار)", lower)
    if b:
        profile.budget_annuel = _parse_number(b.group(1))

    if re.search(r"\b(anglais|english|anglophone)\b", norm):
        profile.langue_formation = "EN"
    elif re.search(r"\b(francais|french|francophone)\b", norm):
        profile.langue_formation = "FR"

    return profile


def merge_profiles(*profiles: Optional[CandidateProfileInput]) -> CandidateProfileInput:
    """Merge profiles; later non-empty values win (stored < this message < explicit form)."""
    merged: Dict[str, Any] = {}
    for p in profiles:
        if p is None:
            continue
        for field in _PROFILE_FIELDS:
            value = getattr(p, field)
            if value not in (None, ""):
                merged[field] = value
    return CandidateProfileInput(**merged)


def profile_has_hints(profile: CandidateProfileInput) -> bool:
    return any(getattr(profile, f) not in (None, "") for f in _PROFILE_FIELDS)


def extract_profile_from_text(
    query: str,
    existing: Optional[CandidateProfileInput] = None,
) -> CandidateProfileInput:
    """Backward-compatible helper: explicit profile values take precedence over text hints."""
    return merge_profiles(parse_profile_from_text(query), existing)


# ---------------------------------------------------------------------------
# Orientation (SA-66)
# ---------------------------------------------------------------------------


def missing_profile_fields(profile: CandidateProfileInput) -> List[str]:
    missing: List[str] = []
    if not profile.diplome:
        missing.append("diplome")
    if not profile.niveau and profile.moyenne is None:
        missing.append("niveau")
    if not profile.domaine:
        missing.append("domaine")
    if not profile.objectifs:
        missing.append("objectifs")
    return missing


def _min_average(condition_text: str) -> Tuple[Optional[float], bool]:
    """Return (minimum average, is_strict) parsed from a published condition."""
    m = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*/\s*20", condition_text)
    if not m:
        return None, False
    norm = normalize_for_matching(condition_text)
    strict = "recommand" not in norm
    return float(m.group(1).replace(",", ".")), strict


def evaluate_orientation_profile(
    db: Session,
    profile: CandidateProfileInput,
    language: str = "fr",
) -> Dict[str, Any]:
    """Check profile completeness, compare it to published prerequisites/fees/language and explain.

    Every reason and warning is derived from catalog data or from the candidate's own answers:
    nothing is estimated or invented.
    """
    missing = missing_profile_fields(profile)
    if missing:
        fields = ", ".join(msg(language, f"field_{m}") for m in missing)
        return {
            "needs_clarification": True,
            "missing_fields": missing,
            "question": f"{msg(language, 'clarify_intro', fields=fields)} {msg(language, 'clarify_optional')}",
            "recommendations": [],
        }

    programs = _resolve_programs(
        db,
        institution_codes=[profile.institution_code] if profile.institution_code else None,
    )

    candidate_rank = diploma_rank(profile.diplome)
    domain_keywords = _domain_keywords(profile.domaine or "")
    goal = normalize_for_matching(profile.objectifs or "")

    scored: List[Tuple[bool, float, Dict[str, Any]]] = []
    for p in programs:
        score = 0.0
        reasons: List[str] = []
        warnings: List[str] = []
        eligible = True

        # 1. Teaching language
        if profile.langue_formation:
            if p.language_of_instruction.upper() == profile.langue_formation.upper():
                score += 2.0
                reasons.append(msg(language, "r_language_ok", lang=p.language_of_instruction))
            else:
                score -= 2.0
                warnings.append(
                    msg(language, "w_language", lang=p.language_of_instruction, pref=profile.langue_formation)
                )

        # 2. Field of interest and goal
        haystack = normalize_for_matching(
            " ".join([p.name_fr or "", p.description_fr or "", p.career_outcomes_fr or "", p.code or ""])
        )
        if any(re.search(rf"\b{re.escape(kw)}", haystack) for kw in domain_keywords):
            score += 3.0
            reasons.append(msg(language, "r_domain", domain=profile.domaine))
        if "ingenieur" in goal and p.track == "INGENIEUR":
            score += 2.0
            reasons.append(msg(language, "r_goal_engineer"))
        elif "ingenieur" in goal and p.track == "PREPA":
            score += 1.5
            reasons.append(msg(language, "r_goal_prepa"))
        elif "licence" in goal and p.track == "LICENCE":
            score += 2.0
            reasons.append(msg(language, "r_goal_licence"))

        # 3. Published admission conditions (latest academic year)
        conditions = p.admission_conditions
        if conditions:
            latest = max(c.academic_year for c in conditions)
            conditions = [c for c in conditions if c.academic_year == latest]
        for cond in conditions:
            if cond.required_diploma:
                required_rank = _required_min_rank(cond.required_diploma)
                if candidate_rank is None or required_rank is None:
                    warnings.append(msg(language, "w_diploma_unknown", required=cond.required_diploma))
                elif candidate_rank >= required_rank:
                    score += 1.5
                    reasons.append(msg(language, "r_diploma_ok", required=cond.required_diploma))
                else:
                    eligible = False
                    score -= 4.0
                    warnings.append(msg(language, "w_diploma", required=cond.required_diploma))
            if cond.condition_fr:
                minimum, strict = _min_average(cond.condition_fr)
                if minimum is not None and profile.moyenne is not None:
                    if profile.moyenne >= minimum:
                        score += 1.0
                        reasons.append(msg(language, "r_average_ok", avg=profile.moyenne, min=minimum))
                    else:
                        score -= 1.5
                        warnings.append(msg(language, "w_average", avg=profile.moyenne, min=minimum))
                        if strict:
                            eligible = False
                else:
                    reasons.append(msg(language, "r_condition", condition=cond.condition_fr))

        # 4. Budget (prefer the annual fee of the latest year)
        fees = sorted(p.tuition_fees, key=lambda f: f.academic_year, reverse=True)
        annual = [f for f in fees if f.fee_type == "ANNUEL"]
        selected_fee = annual[0] if annual else (fees[0] if fees else None)
        annual_fee = float(selected_fee.amount) if selected_fee else None
        if profile.budget_annuel is not None and annual_fee is not None:
            if annual_fee <= profile.budget_annuel:
                score += 2.0
                reasons.append(msg(language, "r_budget_ok", fee=f"{annual_fee:.0f}", budget=f"{profile.budget_annuel:.0f}"))
            else:
                score -= 1.5
                warnings.append(msg(language, "w_budget", fee=f"{annual_fee:.0f}", budget=f"{profile.budget_annuel:.0f}"))

        scored.append(
            (
                eligible,
                score,
                {
                    "program_id": p.id,
                    "program_code": p.code,
                    "program_name": p.name_fr,
                    "institution_code": p.institution.code,
                    "track": p.track,
                    "language": p.language_of_instruction,
                    "annual_fee_tnd": annual_fee,
                    "eligible": eligible,
                    "match_score": round(score, 2),
                    "reasons": reasons,
                    "warnings": warnings,
                },
            )
        )

    # Eligible programs first, then by score.
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {
        "needs_clarification": False,
        "missing_fields": [],
        "question": None,
        "recommendations": [item[2] for item in scored[:3]],
    }


# ---------------------------------------------------------------------------
# Pre-registration & Interview slot field extraction (SA-76)
# ---------------------------------------------------------------------------

_PHONE_EXPLICIT_RE = re.compile(
    r"\b(?:t[eé]l[eé]?phone|t[eé]l|num[eé]ro|gsm|mobile|phone|whatsapp|هاتف|نومرو)\b\s*[:=\-]?\s*(\+?[\d][\d\s\-\.]{6,16}\d)",
    re.IGNORECASE,
)
_PHONE_FALLBACK_RE = re.compile(
    r"(?<!\d)(\+?216[\s\-]?\d{2}[\s\-]?\d{3}[\s\-]?\d{3}|[24579]\d[\s\-]?\d{3}[\s\-]?\d{3})(?!\d)"
)
_BAC_YEAR_RE = re.compile(
    r"\b(?:bac(?:calaur[eé]at)?(?:\s+[\w'-]+){0,3}|ann[eé]e\s+(?:du\s+)?bac|obtenu\s+en|promo(?:tion)?)\s*[:=\-]?\s*(19\d{2}|20[0-3]\d)\b",
    re.IGNORECASE,
)
_BAC_SECTION_RE = re.compile(
    r"\b(?:bac(?:calaur[eé]at)?\s+(?:section\s+|en\s+)?|section\s*[:=\-]?\s*)(math[eé]matiques?|maths|sciences(?:\s+exp[eé]rimentales?)?|informatique|technique|[eé]conomie(?:\s+et\s+gestion)?|lettres|sport)\b",
    re.IGNORECASE,
)
_LEVEL_EXPLICIT_RE = re.compile(
    r"\b(?:niveau\s*[:=\-]?\s*)?(terminale|bac\s*\+\s*\d|l[123]|m[12]|prepa|pr[eé]pa(?:ratoire)?)\b",
    re.IGNORECASE,
)
_MOTIVATION_RE = re.compile(
    r"\b(?:motivation|commentaire|notes?|remarque)\b\s*[:=\-]\s*([^\n]+)",
    re.IGNORECASE,
)
_SLOT_ID_EXPLICIT_RE = re.compile(
    r"(?:cr[eé]neau|creneau|slot|rdv|rendez[\s\-]?vous|entretien|num[eé]ro|numero|n°|#)\s*[:=#n°]?\s*(\d{1,7})\b",
    re.IGNORECASE,
)
_BARE_NUMBER_RE = re.compile(r"^\s*(?:le\s+|#|n°\s*)?(\d{1,7})\s*[.!?]?\s*$", re.IGNORECASE)
_APP_NUMBER_RE = re.compile(r"\b(APP-\d{4}-[A-Z0-9]{4,12})\b", re.IGNORECASE)
_APP_ID_RE = re.compile(
    r"\b(?:candidature|pr[eé]inscription|preinscription|dossier)\s*#?\s*(\d{1,7})\b",
    re.IGNORECASE,
)


def parse_preregistration_fields_from_text(query: str) -> Dict[str, Any]:
    """Extract progressive pre-registration fields present in a candidate message."""
    lower = query.lower()
    norm = normalize_for_matching(query)
    profile = parse_profile_from_text(query)

    parsed: Dict[str, Any] = {}

    phone_match = _PHONE_EXPLICIT_RE.search(query) or _PHONE_FALLBACK_RE.search(query)
    if phone_match:
        raw_phone = re.sub(r"[\s\-\.]+", "", phone_match.group(1).strip())
        digits_only = raw_phone.lstrip("+")
        if 8 <= len(digits_only) <= 15:
            parsed["phone"] = raw_phone

    sec_match = _BAC_SECTION_RE.search(query)
    if sec_match:
        parsed["bac_type"] = " ".join(sec_match.group(1).split()).capitalize()
    elif profile.diplome:
        parsed["bac_type"] = profile.diplome

    yr_match = _BAC_YEAR_RE.search(lower)
    if yr_match:
        year_val = int(yr_match.group(1))
        if 1990 <= year_val <= 2035:
            parsed["bac_year"] = year_val

    if profile.moyenne is not None:
        parsed["bac_average"] = profile.moyenne

    lvl_match = _LEVEL_EXPLICIT_RE.search(lower)
    if lvl_match:
        raw_lvl = " ".join(lvl_match.group(1).split()).lower()
        if raw_lvl == "terminale":
            parsed["current_level"] = "Terminale"
        elif raw_lvl.startswith("bac"):
            parsed["current_level"] = raw_lvl.replace(" ", "").capitalize()
        elif raw_lvl.startswith(("prepa", "prépa")):
            parsed["current_level"] = "Prépa"
        else:
            parsed["current_level"] = raw_lvl.upper()
    elif profile.niveau and not profile.niveau.startswith("Moyenne "):
        parsed["current_level"] = profile.niveau

    if re.search(r"\biit\b", norm):
        parsed["target_campus"] = "IIT"
    elif re.search(r"\bisb\b", norm):
        parsed["target_campus"] = "ISB"

    if profile.objectifs:
        parsed["career_objective"] = profile.objectifs

    mot_match = _MOTIVATION_RE.search(query)
    if mot_match:
        parsed["motivation_text"] = mot_match.group(1).strip()[:2000]

    if re.search(r"\b(brouillon|draft|sans\s+soumettre)\b", norm):
        parsed["save_as_draft"] = True

    return parsed


def parse_interview_booking_fields_from_text(
    query: str,
    *,
    allow_bare_number: bool = False,
) -> Dict[str, Any]:
    """Extract slot ID, application identifier, and modality from a candidate message."""
    norm = normalize_for_matching(query)
    parsed: Dict[str, Any] = {}

    slot_match = _SLOT_ID_EXPLICIT_RE.search(query)
    if slot_match:
        parsed["slot_id"] = int(slot_match.group(1))
    elif allow_bare_number:
        bare = _BARE_NUMBER_RE.match(query)
        if bare:
            parsed["slot_id"] = int(bare.group(1))

    app_num_match = _APP_NUMBER_RE.search(query)
    if app_num_match:
        parsed["application_number"] = app_num_match.group(1).upper()

    app_id_match = _APP_ID_RE.search(query)
    if app_id_match:
        parsed["application_id"] = int(app_id_match.group(1))

    if re.search(r"\b(en\s+ligne|online|visio|distance)\b", norm):
        parsed["modality"] = "ONLINE"
    elif re.search(r"\b(presentiel|sur\s+place|campus|en\s+personne)\b", norm):
        parsed["modality"] = "PRESENTIAL"

    return parsed
