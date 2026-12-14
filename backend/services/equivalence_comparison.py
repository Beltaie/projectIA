"""Course comparison and correspondence scoring engine for SA-71.

Compares verified/extracted candidate courses against official engineering
program curriculum courses using available content, competencies, ECTS credits,
and instructional hours, while computing an indicative equivalence rate and
listing missing official courses without inventing missing criteria.
"""

from dataclasses import dataclass
import re
from typing import Dict, List, Optional, Sequence, Set, Tuple
import unicodedata

from models.catalog import Program, ProgramCourse
from models.equivalence import EquivalenceCourse, EquivalenceDossier
from schemas.equivalence import (
    CandidateMatchedCourseRef,
    CourseComparisonItemOut,
    CourseMatchStatus,
    EquivalenceComparisonResultOut,
    MissingOfficialCourseOut,
    UnmatchedCandidateCourseOut,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS = frozenset(
    {
        "de",
        "des",
        "du",
        "d",
        "la",
        "le",
        "les",
        "l",
        "et",
        "ou",
        "en",
        "a",
        "au",
        "aux",
        "pour",
        "par",
        "avec",
        "dans",
        "sur",
        "un",
        "une",
        "module",
        "cours",
        "matiere",
        "unite",
        "enseignement",
        "ue",
        "ec",
        "ecue",
        "of",
        "and",
        "in",
        "to",
        "for",
        "the",
        "with",
        "introduction",
        "elements",
        "notions",
        "generalites",
        "generales",
        "generale",
        "general",
        "fondements",
        "fondamentaux",
        "fondamentale",
        "avance",
        "avancee",
        "avances",
        "avancees",
        "applique",
        "appliquee",
        "appliques",
        "appliquees",
        "initiation",
        "approfondissement",
        "principes",
    }
)

_ACADEMIC_ABBREVIATIONS: Dict[str, Tuple[str, ...]] = {
    "bd": ("bases", "donnees"),
    "bdd": ("bases", "donnees"),
    "sgbd": ("systemes", "gestion", "bases", "donnees"),
    "algo": ("algorithmique",),
    "algorithme": ("algorithmique",),
    "poo": ("programmation", "orientee", "objet"),
    "oop": ("programmation", "orientee", "objet"),
    "gl": ("genie", "logiciel"),
    "ia": ("intelligence", "artificielle"),
    "ai": ("intelligence", "artificielle"),
    "ml": ("machine", "learning"),
    "dl": ("deep", "learning"),
    "se": ("systemes", "exploitation"),
    "os": ("systemes", "exploitation"),
    "ro": ("recherche", "operationnelle"),
    "proba": ("probabilites",),
    "stat": ("statistiques",),
    "stats": ("statistiques",),
    "dev": ("developpement",),
    "reseaux": ("reseau",),
    "structures": ("structure",),
    "donnees": ("donnee",),
    "systemes": ("systeme",),
    "algorithmes": ("algorithmique",),
    "algorithmiques": ("algorithmique",),
    "logiciels": ("logiciel",),
    "programmes": ("programme",),
    "programmations": ("programmation",),
    "mathematiques": ("mathematique",),
    "statistiques": ("statistique",),
    "probabilites": ("probabilite",),
    "competences": ("competence",),
}

_NOMINAL_WEIGHTS = {
    "content": 0.45,
    "competencies": 0.25,
    "credits": 0.15,
    "hours": 0.15,
}
_MIN_ASSIGN_CONTENT_SCORE = 0.30
_MIN_ASSIGN_OVERALL_SCORE = 0.35
_MATCHED_OVERALL_THRESHOLD = 0.70
_PARTIAL_OVERALL_THRESHOLD = 0.40
_MIN_CREDIT_HOURS_RATIO_FOR_FULL = 0.75


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _normalize_token(tok: str) -> str:
    if len(tok) > 4 and tok.endswith(("s", "x")) and not tok.endswith("ss"):
        tok = tok[:-1]
    return tok


def _tokenize_academic(text: Optional[str]) -> List[str]:
    if not text:
        return []
    lowered = _strip_accents(text).lower()
    raw_tokens = _TOKEN_RE.findall(lowered)
    tokens: List[str] = []
    for raw in raw_tokens:
        if raw in _STOPWORDS:
            continue
        if raw in {"1", "2", "3", "4", "i", "ii", "iii", "iv"}:
            continue
        if raw in _ACADEMIC_ABBREVIATIONS:
            for exp in _ACADEMIC_ABBREVIATIONS[raw]:
                norm_exp = _normalize_token(exp)
                if norm_exp and norm_exp not in _STOPWORDS:
                    tokens.append(norm_exp)
        else:
            norm = _normalize_token(raw)
            if len(norm) >= 2 and norm not in _STOPWORDS:
                tokens.append(norm)
    return tokens


def _bigrams(tokens: Sequence[str]) -> Set[Tuple[str, str]]:
    if len(tokens) < 2:
        return set()
    return {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}


def _token_similarity(t1: str, t2: str) -> float:
    if t1 == t2:
        return 1.0
    if len(t1) >= 5 and len(t2) >= 5 and (t1.startswith(t2[:5]) or t2.startswith(t1[:5])):
        prefix_len = 0
        for c1, c2 in zip(t1, t2):
            if c1 != c2:
                break
            prefix_len += 1
        ratio = prefix_len / max(len(t1), len(t2))
        if ratio >= 0.60:
            return 0.85
    return 0.0


def _soft_token_overlap(tokens_a: Sequence[str], tokens_b: Sequence[str]) -> Tuple[float, float]:
    """Return (dice_similarity, max_containment) handling minor French lexical stems."""
    set_a = list(dict.fromkeys(tokens_a))
    set_b = list(dict.fromkeys(tokens_b))
    if not set_a or not set_b:
        return 0.0, 0.0

    cov_a = sum(max((_token_similarity(ta, tb) for tb in set_b), default=0.0) for ta in set_a)
    cov_b = sum(max((_token_similarity(tb, ta) for ta in set_a), default=0.0) for tb in set_b)

    containment_a = cov_a / len(set_a)
    containment_b = cov_b / len(set_b)
    dice = (cov_a + cov_b) / (len(set_a) + len(set_b))

    bg_a = _bigrams(tokens_a)
    bg_b = _bigrams(tokens_b)
    if bg_a and bg_b:
        bg_overlap = len(bg_a & bg_b) / max(len(bg_a), len(bg_b))
        dice = min(1.0, 0.85 * dice + 0.15 * bg_overlap)

    return min(1.0, dice), min(1.0, max(containment_a, containment_b))


def _effective_hours(
    hours_total: Optional[float],
    hours_lecture: Optional[float],
    hours_td_tp: Optional[float],
) -> Optional[float]:
    if hours_total is not None:
        return float(hours_total)
    if hours_lecture is not None or hours_td_tp is not None:
        return round(float(hours_lecture or 0.0) + float(hours_td_tp or 0.0), 2)
    return None


@dataclass
class _CandidateBundle:
    courses: List[EquivalenceCourse]
    title: str
    description: str
    competencies: List[str]
    credits: Optional[float]
    hours_total: Optional[float]


def _score_bundle_against_target(
    bundle: _CandidateBundle,
    target: ProgramCourse,
) -> Dict[str, object]:
    target_title_tokens = _tokenize_academic(target.title)
    cand_title_tokens = _tokenize_academic(bundle.title)
    title_dice, title_contain = _soft_token_overlap(cand_title_tokens, target_title_tokens)
    title_sim = 0.55 * title_dice + 0.45 * title_contain

    target_desc = (target.description or "").strip()
    cand_desc = (bundle.description or "").strip()
    target_full_tokens = _tokenize_academic(f"{target.title} {target_desc}")
    cand_full_tokens = _tokenize_academic(f"{bundle.title} {cand_desc}")

    if target_desc and cand_desc:
        full_dice, full_contain = _soft_token_overlap(cand_full_tokens, target_full_tokens)
        syllabus_sim = 0.50 * full_dice + 0.50 * full_contain
        content_score = round(min(1.0, 0.55 * title_sim + 0.45 * syllabus_sim), 4)
    elif target_desc or cand_desc:
        _, cross_contain = _soft_token_overlap(cand_full_tokens, target_full_tokens)
        content_score = round(min(1.0, max(title_sim, 0.75 * title_sim + 0.25 * cross_contain)), 4)
    else:
        content_score = round(min(1.0, title_sim), 4)

    # Competency comparison when official competencies are defined.
    official_comps = [str(c).strip() for c in (target.competencies or []) if str(c).strip()]
    covered_comps: List[str] = []
    missing_comps: List[str] = []
    competency_score: Optional[float] = None

    if official_comps and (bundle.competencies or cand_desc):
        comp_scores: List[float] = []
        cand_comp_sources = list(bundle.competencies)
        if cand_desc:
            cand_comp_sources.append(cand_desc)
        cand_comp_sources.append(bundle.title)

        for off_comp in official_comps:
            off_tokens = _tokenize_academic(off_comp)
            if not off_tokens:
                continue
            best_comp_cov = 0.0
            for src in cand_comp_sources:
                src_tokens = _tokenize_academic(src)
                if not src_tokens:
                    continue
                cov = sum(
                    max((_token_similarity(ot, st) for st in src_tokens), default=0.0)
                    for ot in off_tokens
                ) / len(off_tokens)
                if cov > best_comp_cov:
                    best_comp_cov = cov
            comp_scores.append(min(1.0, best_comp_cov))
            if best_comp_cov >= 0.55:
                covered_comps.append(off_comp)
            else:
                missing_comps.append(off_comp)

        if comp_scores:
            competency_score = round(sum(comp_scores) / len(comp_scores), 4)
    elif official_comps:
        missing_comps = list(official_comps)

    # Credits comparison when both sides provide numeric ECTS/credits.
    target_credits = float(target.credits) if target.credits is not None else None
    credits_ratio: Optional[float] = None
    credits_delta: Optional[float] = None
    if bundle.credits is not None and target_credits is not None and target_credits > 0:
        credits_ratio = round(min(1.0, bundle.credits / target_credits), 4)
        credits_delta = round(bundle.credits - target_credits, 2)

    # Instructional hours comparison when both sides provide numeric hours.
    target_hours = _effective_hours(target.hours_total, target.hours_lecture, target.hours_td_tp)
    hours_ratio: Optional[float] = None
    hours_delta: Optional[float] = None
    if bundle.hours_total is not None and target_hours is not None and target_hours > 0:
        hours_ratio = round(min(1.0, bundle.hours_total / target_hours), 4)
        hours_delta = round(bundle.hours_total - target_hours, 2)

    criteria_used: List[str] = ["content"]
    weighted_sum = _NOMINAL_WEIGHTS["content"] * content_score
    weight_total = _NOMINAL_WEIGHTS["content"]

    if competency_score is not None:
        criteria_used.append("competencies")
        weighted_sum += _NOMINAL_WEIGHTS["competencies"] * competency_score
        weight_total += _NOMINAL_WEIGHTS["competencies"]
    if credits_ratio is not None:
        criteria_used.append("credits")
        weighted_sum += _NOMINAL_WEIGHTS["credits"] * credits_ratio
        weight_total += _NOMINAL_WEIGHTS["credits"]
    if hours_ratio is not None:
        criteria_used.append("hours")
        weighted_sum += _NOMINAL_WEIGHTS["hours"] * hours_ratio
        weight_total += _NOMINAL_WEIGHTS["hours"]

    overall_score = weighted_sum / weight_total if weight_total > 0 else 0.0

    # Guardrail: matching credits/hours alone cannot validate unrelated course topics.
    if content_score < 0.25 and (competency_score or 0.0) < 0.35:
        overall_score = min(overall_score, content_score)

    overall_score = round(min(1.0, max(0.0, overall_score)), 4)

    return {
        "overall_score": overall_score,
        "content_score": content_score,
        "competency_score": competency_score,
        "credits_ratio": credits_ratio,
        "hours_ratio": hours_ratio,
        "credits_delta": credits_delta,
        "hours_delta": hours_delta,
        "covered_competencies": covered_comps,
        "missing_competencies": missing_comps,
        "criteria_used": criteria_used,
    }


def _bundle_from_courses(courses: Sequence[EquivalenceCourse]) -> _CandidateBundle:
    titles = [c.title.strip() for c in courses if c.title and c.title.strip()]
    descs = [c.description.strip() for c in courses if c.description and c.description.strip()]
    comps: List[str] = []
    seen_comp: Set[str] = set()
    for course in courses:
        for item in course.competencies or []:
            cleaned = str(item).strip()
            if cleaned and cleaned.lower() not in seen_comp:
                seen_comp.add(cleaned.lower())
                comps.append(cleaned)

    credit_vals = [float(c.credits) for c in courses if c.credits is not None]
    credits = round(sum(credit_vals), 2) if credit_vals else None

    hour_vals = [_effective_hours(c.hours_total, c.hours_lecture, c.hours_td_tp) for c in courses]
    non_null_hours = [h for h in hour_vals if h is not None]
    hours_total = round(sum(non_null_hours), 2) if non_null_hours else None

    return _CandidateBundle(
        courses=list(courses),
        title=" / ".join(titles),
        description="\n".join(descs),
        competencies=comps,
        credits=credits,
        hours_total=hours_total,
    )


def _classify_status(metrics: Dict[str, object]) -> Tuple[CourseMatchStatus, str]:
    overall = float(metrics["overall_score"])
    credits_ratio = metrics["credits_ratio"]
    hours_ratio = metrics["hours_ratio"]
    credits_delta = metrics["credits_delta"]
    hours_delta = metrics["hours_delta"]
    missing_comps = metrics["missing_competencies"]

    credit_ok = credits_ratio is None or float(credits_ratio) >= _MIN_CREDIT_HOURS_RATIO_FOR_FULL
    hours_ok = hours_ratio is None or float(hours_ratio) >= _MIN_CREDIT_HOURS_RATIO_FOR_FULL

    if overall >= _MATCHED_OVERALL_THRESHOLD and credit_ok and hours_ok:
        return "MATCHED", "Correspondance élevée sur les critères disponibles."

    reasons: List[str] = []
    if not credit_ok and credits_delta is not None:
        reasons.append(f"déficit de crédits ({credits_delta:+.1f} ECTS)")
    if not hours_ok and hours_delta is not None:
        reasons.append(f"volume horaire insuffisant ({hours_delta:+.1f} h)")
    if missing_comps:
        reasons.append(f"{len(missing_comps)} compétence(s) officielle(s) non couverte(s)")

    if overall >= _PARTIAL_OVERALL_THRESHOLD or (overall >= _MATCHED_OVERALL_THRESHOLD and not (credit_ok and hours_ok)):
        detail = ", ".join(reasons) if reasons else "recouvrement partiel du contenu ou des critères"
        return "PARTIAL", f"Correspondance partielle : {detail}."

    return "MISSING", "Aucune matière candidat suffisamment proche sur le contenu."


def compare_dossier_to_curriculum(
    dossier: EquivalenceDossier,
    target_program: Program,
    official_courses: Sequence[ProgramCourse],
    candidate_courses: Sequence[EquivalenceCourse],
) -> EquivalenceComparisonResultOut:
    """Compare candidate dossier courses with official engineering program modules."""
    # Pairwise scoring matrix: assign each candidate course to at most one best official course.
    pair_metrics: Dict[Tuple[int, int], Dict[str, object]] = {}
    assignments: Dict[int, List[Tuple[EquivalenceCourse, float]]] = {t.id: [] for t in official_courses}
    best_per_candidate: Dict[int, Tuple[Optional[ProgramCourse], float]] = {}

    for cand in candidate_courses:
        cand_bundle = _bundle_from_courses([cand])
        best_target: Optional[ProgramCourse] = None
        best_score = 0.0
        best_assign_target: Optional[ProgramCourse] = None
        best_assign_score = 0.0

        for target in official_courses:
            metrics = _score_bundle_against_target(cand_bundle, target)
            pair_metrics[(cand.id, target.id)] = metrics
            overall = float(metrics["overall_score"])
            content = float(metrics["content_score"])

            if overall > best_score:
                best_score = overall
                best_target = target
            if (
                content >= _MIN_ASSIGN_CONTENT_SCORE
                and overall >= _MIN_ASSIGN_OVERALL_SCORE
                and overall > best_assign_score
            ):
                best_assign_score = overall
                best_assign_target = target

        best_per_candidate[cand.id] = (best_target, round(best_score, 4))
        if best_assign_target is not None:
            assignments[best_assign_target.id].append((cand, best_assign_score))

    # Build per-official-course comparison results.
    comparisons: List[CourseComparisonItemOut] = []
    missing_courses: List[MissingOfficialCourseOut] = []
    matched_count = 0
    partial_count = 0
    missing_count = 0

    raw_weights: List[float] = []
    effective_scores: List[float] = []
    official_credits_sum = 0.0
    covered_credits_sum = 0.0
    official_hours_sum = 0.0
    covered_hours_sum = 0.0

    known_official_credits = [float(t.credits) for t in official_courses if t.credits is not None and float(t.credits) > 0]
    default_credit_weight = (
        sum(known_official_credits) / len(known_official_credits) if known_official_credits else 1.0
    )

    for target in official_courses:
        assigned_pairs = assignments.get(target.id, [])
        t_credits = float(target.credits) if target.credits is not None else None
        t_hours = _effective_hours(target.hours_total, target.hours_lecture, target.hours_td_tp)
        t_comps = [str(c) for c in (target.competencies or [])]

        if not assigned_pairs:
            best_raw = max(
                (float(pair_metrics[(c.id, target.id)]["overall_score"]) for c in candidate_courses),
                default=0.0,
            )
            missing_count += 1
            reason = (
                "Aucune matière équivalente trouvée dans le dossier du candidat."
                if best_raw < 0.20
                else f"Similarité insuffisante (meilleur score indicatif : {best_raw:.2f})."
            )
            comparisons.append(
                CourseComparisonItemOut(
                    official_course_id=target.id,
                    official_code=target.code,
                    official_title=target.title,
                    semester=target.semester,
                    is_required=target.is_required,
                    official_credits=t_credits,
                    official_hours_total=t_hours,
                    official_competencies=t_comps,
                    status="MISSING",
                    overall_score=0.0,
                    content_score=0.0,
                    competency_score=0.0 if t_comps else None,
                    credits_ratio=None,
                    hours_ratio=None,
                    matched_candidate_credits=None,
                    matched_candidate_hours_total=None,
                    credits_delta=None,
                    hours_delta=None,
                    covered_competencies=[],
                    missing_competencies=t_comps,
                    criteria_used=["content"],
                    matched_candidate_courses=[],
                    explanation=reason,
                )
            )
            missing_courses.append(
                MissingOfficialCourseOut(
                    official_course_id=target.id,
                    code=target.code,
                    title=target.title,
                    semester=target.semester,
                    is_required=target.is_required,
                    credits=t_credits,
                    hours_total=t_hours,
                    best_candidate_score=round(best_raw, 4),
                    reason=reason,
                )
            )
            effective_score = 0.0
        else:
            assigned_courses = [c for c, _ in assigned_pairs]
            combined_bundle = _bundle_from_courses(assigned_courses)
            metrics = _score_bundle_against_target(combined_bundle, target)
            status, explanation = _classify_status(metrics)

            if status == "MATCHED":
                matched_count += 1
            elif status == "PARTIAL":
                partial_count += 1
            else:
                missing_count += 1

            refs = [
                CandidateMatchedCourseRef(
                    candidate_course_id=cand.id,
                    code=cand.code,
                    title=cand.title,
                    credits=float(cand.credits) if cand.credits is not None else None,
                    hours_total=_effective_hours(cand.hours_total, cand.hours_lecture, cand.hours_td_tp),
                    is_verified_by_candidate=cand.is_verified_by_candidate,
                    pairwise_score=round(pair_score, 4),
                )
                for cand, pair_score in sorted(assigned_pairs, key=lambda x: -x[1])
            ]

            item_out = CourseComparisonItemOut(
                official_course_id=target.id,
                official_code=target.code,
                official_title=target.title,
                semester=target.semester,
                is_required=target.is_required,
                official_credits=t_credits,
                official_hours_total=t_hours,
                official_competencies=t_comps,
                status=status,
                overall_score=float(metrics["overall_score"]),
                content_score=float(metrics["content_score"]),
                competency_score=metrics["competency_score"],
                credits_ratio=metrics["credits_ratio"],
                hours_ratio=metrics["hours_ratio"],
                matched_candidate_credits=combined_bundle.credits,
                matched_candidate_hours_total=combined_bundle.hours_total,
                credits_delta=metrics["credits_delta"],
                hours_delta=metrics["hours_delta"],
                covered_competencies=list(metrics["covered_competencies"]),
                missing_competencies=list(metrics["missing_competencies"]),
                criteria_used=list(metrics["criteria_used"]),
                matched_candidate_courses=refs,
                explanation=explanation,
            )
            comparisons.append(item_out)
            if status == "MISSING":
                missing_courses.append(
                    MissingOfficialCourseOut(
                        official_course_id=target.id,
                        code=target.code,
                        title=target.title,
                        semester=target.semester,
                        is_required=target.is_required,
                        credits=t_credits,
                        hours_total=t_hours,
                        best_candidate_score=float(metrics["overall_score"]),
                        reason=explanation,
                    )
                )
                effective_score = 0.0
            else:
                effective_score = float(metrics["overall_score"])

        weight = t_credits if (t_credits is not None and t_credits > 0) else default_credit_weight
        raw_weights.append(weight)
        effective_scores.append(effective_score)

        if t_credits is not None and t_credits > 0:
            official_credits_sum += t_credits
            covered_credits_sum += t_credits * effective_score
        if t_hours is not None and t_hours > 0:
            official_hours_sum += t_hours
            covered_hours_sum += t_hours * effective_score

    total_weight = sum(raw_weights)
    indicative_rate = (
        round(100.0 * sum(w * s for w, s in zip(raw_weights, effective_scores)) / total_weight, 2)
        if total_weight > 0
        else 0.0
    )

    assigned_candidate_ids = {cand.id for pairs in assignments.values() for cand, _ in pairs}
    unmatched_candidates: List[UnmatchedCandidateCourseOut] = []
    for cand in candidate_courses:
        if cand.id in assigned_candidate_ids:
            continue
        best_target, best_score = best_per_candidate.get(cand.id, (None, 0.0))
        unmatched_candidates.append(
            UnmatchedCandidateCourseOut(
                candidate_course_id=cand.id,
                code=cand.code,
                title=cand.title,
                credits=float(cand.credits) if cand.credits is not None else None,
                hours_total=_effective_hours(cand.hours_total, cand.hours_lecture, cand.hours_td_tp),
                best_official_title=best_target.title if best_target else None,
                best_score=best_score,
            )
        )

    warnings: List[str] = []
    unverified_count = sum(1 for c in candidate_courses if not c.is_verified_by_candidate)
    if unverified_count > 0:
        warnings.append(
            f"{unverified_count} matière(s) du dossier n'ont pas encore été vérifiées/corrigées par le candidat."
        )
    missing_cand_credits = sum(1 for c in candidate_courses if c.credits is None)
    if missing_cand_credits:
        warnings.append(
            f"{missing_cand_credits} matière(s) candidat sans crédits ECTS renseignés : calcul adapté aux critères disponibles."
        )
    missing_cand_hours = sum(
        1 for c in candidate_courses if _effective_hours(c.hours_total, c.hours_lecture, c.hours_td_tp) is None
    )
    if missing_cand_hours:
        warnings.append(
            f"{missing_cand_hours} matière(s) candidat sans volume horaire renseigné : calcul adapté aux critères disponibles."
        )

    return EquivalenceComparisonResultOut(
        dossier_id=dossier.id,
        dossier_number=dossier.dossier_number,
        target_program_id=target_program.id,
        target_program_code=target_program.code,
        target_program_name=target_program.name_fr,
        indicative_equivalence_rate=indicative_rate,
        total_official_courses=len(official_courses),
        matched_courses_count=matched_count,
        partial_courses_count=partial_count,
        missing_courses_count=missing_count,
        official_credits_total=round(official_credits_sum, 2),
        covered_credits_indicative=round(covered_credits_sum, 2),
        official_hours_total=round(official_hours_sum, 2),
        covered_hours_indicative=round(covered_hours_sum, 2),
        has_unverified_candidate_courses=unverified_count > 0,
        course_comparisons=comparisons,
        missing_courses=missing_courses,
        unmatched_candidate_courses=unmatched_candidates,
        warnings=warnings,
        disclaimer=(
            "Résultat strictement indicatif calculé automatiquement à partir des critères disponibles ; "
            "la décision finale d'équivalence relève exclusivement du responsable pédagogique."
        ),
    )
