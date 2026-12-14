"""Structured extraction of candidate transcripts and course descriptions (SA-70).

Builds directly on `document_extraction.ExtractionResult` (SA-44) using
deterministic parsing rules so extracted fields are never hallucinated and remain
traceable for candidate verification/correction.
"""

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

from services.document_extraction import ExtractedSection, ExtractedTable, ExtractionResult

_SUMMARY_ROW_RE = re.compile(
    r"^(?:total|somme|moyenne\s+g[eé]n[eé]rale|r[eé]sultat|d[eé]cision(?:\s+du\s+jury)?|mention|rang|observations?|signature)\b",
    re.IGNORECASE,
)
_METADATA_LINE_PREFIX_RE = re.compile(
    r"^(?:cr[eé]dits?|ects|volume\s+horaire|vh|cm|td|tp|note|moyenne|comp[eé]tences?|objectifs?|contenu|programme|pr[eé]requis|[eé]tablissement|universit[eé]|institut|facult[eé]|[eé]cole|dipl[oô]me|fili[eè]re|parcours|sp[eé]cialit[eé]|formation|ann[eé]e)\b",
    re.IGNORECASE,
)
_SUBSECTION_TITLE_RE = re.compile(
    r"^(?:objectifs?|comp[eé]tences?(?:\s+vis[eé]es)?|acquis(?:\s+d'apprentissage)?|contenu(?:\s+du\s+(?:cours|programme|module))?|programme|sommaire|pr[eé]requis|bibliographie|modalit[eé]s|evaluation|[eé]valuation|volume\s+horaire|cr[eé]dits?|m[eé]thode|introduction|contenu\s+principal)\b",
    re.IGNORECASE,
)
_COURSE_CODE_PREFIX_RE = re.compile(
    r"^([A-Z]{2,6}(?:[-_ ]?\d{2,4}[A-Z]?)?)\s*(?:[-:|]\s*|\s+)(.{3,})$"
)
_EXPLICIT_COURSE_LABEL_RE = re.compile(
    r"^(?:mati[eè]re|module|cours|ue|ecue|unit[eé]\s+d'enseignement|intitul[eé])\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
_DESCR_DOC_PREFIX_RE = re.compile(
    r"^(?:descriptif(?:\s+de\s+mati[eè]re)?|fiche\s+mati[eè]re|syllabus)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
_SEMESTER_RE = re.compile(
    r"\b(?:semestre\s*\d+|s[1-9]\d*|l[1-3]\s*[-/]?\s*s[1-6]|m[1-2]\s*[-/]?\s*s[1-4]|tronc\s+commun)\b",
    re.IGNORECASE,
)
_ACAD_YEAR_RE = re.compile(r"\b(20\d{2})\s*[-/]\s*(20\d{2})\b")
_INSTITUTION_LINE_RE = re.compile(
    r"^(?:[eé]tablissement|universit[eé]|institut|facult[eé]|[eé]cole)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
_INSTITUTION_NAME_RE = re.compile(
    r"^((?:institut|universit[eé]|facult[eé]|[eé]cole)\s+(?:sup[eé]rieure?|nationale?|internationale?|priv[eé]e?|de\s+|des\s+).{3,120})$",
    re.IGNORECASE,
)
_DIPLOMA_LINE_RE = re.compile(
    r"^(?:dipl[oô]me|fili[eè]re|parcours|sp[eé]cialit[eé]|formation|niveau)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
_GRADE_SCALE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)")
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_CREDITS_INLINE_RE = re.compile(
    r"(?:cr[eé]dits?(?:\s*ects)?\s*[:\-]?\s*(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)\s*(?:cr[eé]dits?|ects))\b",
    re.IGNORECASE,
)
_EXPLICIT_HOURS_TOTAL_RE = re.compile(
    r"\b(?:volume\s+horaire(?:\s+total)?|vh|total(?:\s+(?:horaire|heures?))?)\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*(?:h|heures?)?\b",
    re.IGNORECASE,
)
_STANDALONE_HOURS_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(?:h|heures?)\b", re.IGNORECASE)
_CM_HOURS_RE = re.compile(r"\b(?:cm|cours(?:\s+magistral)?)\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*h?\b", re.IGNORECASE)
_TD_TP_HOURS_RE = re.compile(r"\b(?:td(?:\s*/\s*tp)?|tp)\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*h?\b", re.IGNORECASE)
_NOTE_INLINE_RE = re.compile(
    r"(?:note|moyenne)\s*[:\-]?\s*(\d+(?:[.,]\d+)?(?:\s*/\s*\d+(?:[.,]\d+)?)?)",
    re.IGNORECASE,
)


@dataclass
class ExtractedCourseCandidate:
    title: str
    code: Optional[str] = None
    semester: Optional[str] = None
    academic_year: Optional[str] = None
    credits: Optional[float] = None
    hours_total: Optional[float] = None
    hours_lecture: Optional[float] = None
    hours_td_tp: Optional[float] = None
    grade: Optional[float] = None
    grade_scale: Optional[float] = None
    grade_raw: Optional[str] = None
    description: Optional[str] = None
    competencies: List[str] = field(default_factory=list)
    extraction_confidence: float = 0.75


@dataclass
class EquivalenceExtractionBundle:
    metadata: Dict[str, Any]
    courses: List[ExtractedCourseCandidate]


def _normalize_header(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_text).strip().lower()


def _parse_float(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    cleaned = value.strip().replace(",", ".")
    match = _NUMBER_RE.search(cleaned)
    if not match:
        return None
    try:
        return round(float(match.group(0)), 2)
    except ValueError:
        return None


def _parse_grade(raw: Optional[str]) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    if not raw:
        return None, None, None
    cleaned = " ".join(raw.split())
    if not cleaned or cleaned in {"-", "--", "N/A", "NA"}:
        return None, None, None

    scale_match = _GRADE_SCALE_RE.search(cleaned)
    if scale_match:
        val = _parse_float(scale_match.group(1))
        scale = _parse_float(scale_match.group(2))
        if val is not None and scale and scale > 0 and val <= scale and scale <= 100:
            return val, scale, cleaned

    num = _parse_float(cleaned)
    if num is not None and 0.0 <= num <= 100.0 and re.fullmatch(r"[\d.,\s/]+", cleaned):
        scale = 20.0 if num <= 20.0 else 100.0
        return num, scale, cleaned

    return None, None, cleaned[:40]


def _split_code_and_title(text: str) -> Tuple[Optional[str], str]:
    cleaned = " ".join((text or "").split())
    prefix_match = _COURSE_CODE_PREFIX_RE.match(cleaned)
    if not prefix_match:
        return None, cleaned
    candidate_code = prefix_match.group(1).strip()
    candidate_title = prefix_match.group(2).strip()
    # Require at least one digit in the code to avoid splitting normal uppercase acronyms like "IA".
    if not any(ch.isdigit() for ch in candidate_code):
        return None, cleaned
    return candidate_code[:50], candidate_title


def _split_competencies(text: str) -> List[str]:
    if not text:
        return []
    parts = re.split(r"[\n;•●▪\-–]+", text)
    results: List[str] = []
    seen = set()
    for part in parts:
        item = " ".join(part.split()).strip(" .:")
        if 3 <= len(item) <= 180 and item.lower() not in seen:
            seen.add(item.lower())
            results.append(item)
    return results


def _detect_semester(text: str) -> Optional[str]:
    match = _SEMESTER_RE.search(text or "")
    return " ".join(match.group(0).split())[:40] if match else None


def _detect_academic_year(text: str) -> Optional[str]:
    for match in _ACAD_YEAR_RE.finditer(text or ""):
        y1, y2 = int(match.group(1)), int(match.group(2))
        if y2 == y1 + 1:
            return f"{y1}/{y2}"
    return None


def _extract_document_metadata(result: ExtractionResult) -> Dict[str, Any]:
    full_text = result.full_text
    detected_institution: Optional[str] = None
    detected_diploma: Optional[str] = None
    detected_year = _detect_academic_year(full_text)
    semesters: List[str] = []

    for line in full_text.splitlines():
        cleaned = " ".join(line.split())
        if not cleaned:
            continue
        if detected_institution is None:
            inst_match = _INSTITUTION_LINE_RE.match(cleaned) or _INSTITUTION_NAME_RE.match(cleaned)
            if inst_match:
                detected_institution = inst_match.group(1).strip()[:200]
        if detected_diploma is None:
            dip_match = _DIPLOMA_LINE_RE.match(cleaned)
            if dip_match:
                detected_diploma = dip_match.group(1).strip()[:200]
        sem = _detect_semester(cleaned)
        if sem and sem not in semesters:
            semesters.append(sem)

    return {
        "detected_institution": detected_institution,
        "detected_diploma": detected_diploma,
        "detected_academic_year": detected_year,
        "detected_semesters": semesters[:12],
        "sections_count": len(result.sections),
        "tables_count": len(result.tables),
        "unreadable_pages": list(result.unreadable_pages),
    }


def _classify_table_columns(headers: List[str]) -> Dict[str, int]:
    mapping: Dict[str, int] = {}
    for idx, raw_header in enumerate(headers):
        h = _normalize_header(raw_header)
        if not h:
            continue
        if "code" in h or h in {"ref", "reference", "id"}:
            mapping.setdefault("code", idx)
        elif any(
            key in h
            for key in (
                "matiere",
                "intitule",
                "module",
                "libelle",
                "designation",
                "cours",
                "subject",
                "course",
                "ue",
                "ecue",
            )
        ):
            mapping.setdefault("title", idx)
        elif any(key in h for key in ("semestre", "sem", "periode", "niveau")):
            mapping.setdefault("semester", idx)
        elif "annee" in h or "year" in h:
            mapping.setdefault("academic_year", idx)
        elif "ects" in h or "credit" in h:
            mapping.setdefault("credits", idx)
        elif h == "cm" or "cours magistral" in h:
            mapping.setdefault("hours_lecture", idx)
        elif h == "td" or "travaux diriges" in h:
            mapping.setdefault("hours_td", idx)
        elif h == "tp" or "travaux pratiques" in h:
            mapping.setdefault("hours_tp", idx)
        elif "td" in h or "tp" in h:
            mapping.setdefault("hours_td_tp", idx)
        elif any(key in h for key in ("volume horaire", "vh", "heure", "duree", "hours")):
            mapping.setdefault("hours_total", idx)
        elif any(key in h for key in ("note", "moyenne", "grade", "score", "resultat")):
            mapping.setdefault("grade", idx)
        elif any(key in h for key in ("description", "contenu", "programme", "syllabus")):
            mapping.setdefault("description", idx)
        elif any(key in h for key in ("competence", "objectif", "acquis")):
            mapping.setdefault("competencies", idx)
    return mapping


def _extract_courses_from_table(table: ExtractedTable, default_year: Optional[str]) -> List[ExtractedCourseCandidate]:
    if not table.rows:
        return []
    col_map = _classify_table_columns(table.headers) if table.headers else {}
    if "title" not in col_map:
        return []

    courses: List[ExtractedCourseCandidate] = []
    for row in table.data_rows:
        if len(row) <= col_map["title"]:
            continue
        raw_title = " ".join(row[col_map["title"]].split())
        if not raw_title or _SUMMARY_ROW_RE.match(raw_title) or re.fullmatch(r"[\d\s.,/\-]+", raw_title):
            continue

        code = row[col_map["code"]].strip() if "code" in col_map and col_map["code"] < len(row) else None
        code = code or None
        split_code, cleaned_title = _split_code_and_title(raw_title)
        if not code and split_code:
            code = split_code
        if not cleaned_title:
            continue

        semester = (
            row[col_map["semester"]].strip() or None
            if "semester" in col_map and col_map["semester"] < len(row)
            else None
        )
        row_year = (
            _detect_academic_year(row[col_map["academic_year"]]) or row[col_map["academic_year"]].strip() or None
            if "academic_year" in col_map and col_map["academic_year"] < len(row)
            else default_year
        )
        credits = (
            _parse_float(row[col_map["credits"]])
            if "credits" in col_map and col_map["credits"] < len(row)
            else None
        )
        if credits is not None and not (0.0 <= credits <= 60.0):
            credits = None

        hours_lecture = (
            _parse_float(row[col_map["hours_lecture"]])
            if "hours_lecture" in col_map and col_map["hours_lecture"] < len(row)
            else None
        )
        hours_td_tp = (
            _parse_float(row[col_map["hours_td_tp"]])
            if "hours_td_tp" in col_map and col_map["hours_td_tp"] < len(row)
            else None
        )
        if hours_td_tp is None and ("hours_td" in col_map or "hours_tp" in col_map):
            td_val = (
                _parse_float(row[col_map["hours_td"]])
                if "hours_td" in col_map and col_map["hours_td"] < len(row)
                else None
            )
            tp_val = (
                _parse_float(row[col_map["hours_tp"]])
                if "hours_tp" in col_map and col_map["hours_tp"] < len(row)
                else None
            )
            if td_val is not None or tp_val is not None:
                hours_td_tp = round((td_val or 0.0) + (tp_val or 0.0), 2)
        hours_total = (
            _parse_float(row[col_map["hours_total"]])
            if "hours_total" in col_map and col_map["hours_total"] < len(row)
            else None
        )
        if hours_total is None and (hours_lecture is not None or hours_td_tp is not None):
            hours_total = round((hours_lecture or 0.0) + (hours_td_tp or 0.0), 2)
        if hours_total is not None and not (0.0 <= hours_total <= 500.0):
            hours_total = None

        grade_cell = row[col_map["grade"]] if "grade" in col_map and col_map["grade"] < len(row) else None
        grade, grade_scale, grade_raw = _parse_grade(grade_cell)

        description = (
            row[col_map["description"]].strip() or None
            if "description" in col_map and col_map["description"] < len(row)
            else None
        )
        competencies = (
            _split_competencies(row[col_map["competencies"]])
            if "competencies" in col_map and col_map["competencies"] < len(row)
            else []
        )

        courses.append(
            ExtractedCourseCandidate(
                title=cleaned_title[:255],
                code=code[:50] if code else None,
                semester=semester[:40] if semester else None,
                academic_year=row_year[:20] if row_year else None,
                credits=credits,
                hours_total=hours_total,
                hours_lecture=hours_lecture,
                hours_td_tp=hours_td_tp,
                grade=grade,
                grade_scale=grade_scale,
                grade_raw=grade_raw,
                description=description,
                competencies=competencies,
                extraction_confidence=0.92,
            )
        )
    return courses


def _extract_inline_course_metrics(text: str) -> Dict[str, Any]:
    credits = None
    cred_match = _CREDITS_INLINE_RE.search(text)
    if cred_match:
        credits = _parse_float(cred_match.group(1) or cred_match.group(2))
        if credits is not None and not (0.0 <= credits <= 60.0):
            credits = None

    cm_match = _CM_HOURS_RE.search(text)
    hours_lecture = _parse_float(cm_match.group(1)) if cm_match else None

    td_tp_matches = [_parse_float(m.group(1)) for m in _TD_TP_HOURS_RE.finditer(text)]
    td_tp_vals = [v for v in td_tp_matches if v is not None]
    hours_td_tp = round(sum(td_tp_vals), 2) if td_tp_vals else None

    hours_total = None
    for h_match in _EXPLICIT_HOURS_TOTAL_RE.finditer(text):
        val = _parse_float(h_match.group(1))
        if val is not None and 1.0 <= val <= 500.0:
            hours_total = val
            break
    if hours_total is None and (hours_lecture is not None or hours_td_tp is not None):
        hours_total = round((hours_lecture or 0.0) + (hours_td_tp or 0.0), 2)
    if hours_total is None:
        for h_match in _STANDALONE_HOURS_RE.finditer(text):
            val = _parse_float(h_match.group(1))
            if val is not None and 1.0 <= val <= 500.0:
                hours_total = val
                break

    grade, grade_scale, grade_raw = (None, None, None)
    note_match = _NOTE_INLINE_RE.search(text)
    if note_match:
        grade, grade_scale, grade_raw = _parse_grade(note_match.group(1))
    else:
        scale_match = _GRADE_SCALE_RE.search(text)
        if scale_match:
            grade, grade_scale, grade_raw = _parse_grade(scale_match.group(0))

    return {
        "credits": credits,
        "hours_total": hours_total,
        "hours_lecture": hours_lecture,
        "hours_td_tp": hours_td_tp,
        "grade": grade,
        "grade_scale": grade_scale,
        "grade_raw": grade_raw,
    }


def _extract_courses_from_lines(
    result: ExtractionResult,
    default_year: Optional[str],
    skip_lines: Optional[set[str]] = None,
) -> List[ExtractedCourseCandidate]:
    courses: List[ExtractedCourseCandidate] = []
    current_semester: Optional[str] = None
    ignored = skip_lines or set()

    for line in result.full_text.splitlines():
        cleaned = " ".join(line.split())
        if (
            not cleaned
            or cleaned in ignored
            or len(cleaned) > 180
            or _SUMMARY_ROW_RE.match(cleaned)
            or _METADATA_LINE_PREFIX_RE.match(cleaned)
        ):
            continue

        if len(cleaned) <= 60 and _SEMESTER_RE.fullmatch(cleaned.strip(" :#-")):
            current_semester = _detect_semester(cleaned)
            continue

        sem_heading = _detect_semester(cleaned)
        if sem_heading and len(cleaned) <= 45 and "|" not in cleaned and not _NOTE_INLINE_RE.search(cleaned):
            current_semester = sem_heading
            continue

        if "|" in cleaned:
            parts = [p.strip() for p in cleaned.split("|") if p.strip()]
            if len(parts) >= 2 and not _SUMMARY_ROW_RE.match(parts[0]):
                if re.fullmatch(r"[A-Z]{2,6}[-_]?\d{2,4}[A-Z]?", parts[0]):
                    code = parts[0]
                    title = parts[1]
                    rest_parts = parts[2:]
                else:
                    code, title = _split_code_and_title(parts[0])
                    rest_parts = parts[1:]
                if not title or re.fullmatch(r"[\d.,/\s-]+", title) or _METADATA_LINE_PREFIX_RE.match(title):
                    continue
                if title.lower() in {"matiere", "matière", "intitule", "intitulé", "module", "code"}:
                    continue
                metrics = _extract_inline_course_metrics(" ".join(rest_parts))
                if any(v is not None for v in metrics.values()) or code:
                    courses.append(
                        ExtractedCourseCandidate(
                            title=title[:255],
                            code=code,
                            semester=current_semester,
                            academic_year=default_year,
                            **metrics,
                            extraction_confidence=0.78,
                        )
                    )
                continue

        explicit_match = _EXPLICIT_COURSE_LABEL_RE.match(cleaned)
        if explicit_match:
            tail = explicit_match.group(1).strip()
            # Separate title before metadata separators like "- Note : ..." or "- 5 ECTS".
            title_part = re.split(
                r"\s+[-–]\s+(?=(?:note|moyenne|cr[eé]dits?|ects|volume|vh|\d+(?:[.,]\d+)?\s*/))",
                tail,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip()
            code, title = _split_code_and_title(title_part)
            metrics = _extract_inline_course_metrics(tail)
            if title and not _SUMMARY_ROW_RE.match(title):
                courses.append(
                    ExtractedCourseCandidate(
                        title=title[:255],
                        code=code,
                        semester=current_semester,
                        academic_year=default_year,
                        **metrics,
                        extraction_confidence=0.72,
                    )
                )
            continue

        code, rest = _split_code_and_title(cleaned)
        if code and rest:
            metrics = _extract_inline_course_metrics(rest)
            if any(metrics[k] is not None for k in ("credits", "hours_total", "grade")):
                title_only = re.split(
                    r"\s+(?=(?:\d+(?:[.,]\d+)?\s*/|\d+(?:[.,]\d+)?\s*(?:ects|cr[eé]dits?|h\b)))",
                    rest,
                    maxsplit=1,
                    flags=re.IGNORECASE,
                )[0].strip(" -–:")
                if title_only:
                    courses.append(
                        ExtractedCourseCandidate(
                            title=title_only[:255],
                            code=code,
                            semester=current_semester,
                            academic_year=default_year,
                            **metrics,
                            extraction_confidence=0.75,
                        )
                    )
    return courses


def _is_generic_doc_header(title: str) -> bool:
    norm = _normalize_header(title)
    return norm in {
        "contenu principal",
        "introduction",
        "relevé de notes",
        "releve de notes",
        "descriptif des matieres",
        "descriptif de matieres",
        "programme",
    } or norm.startswith(("relevé de notes", "releve de notes", "universite", "institut", "ecole"))


def _extract_courses_from_sections(
    sections: List[ExtractedSection],
    default_year: Optional[str],
) -> List[ExtractedCourseCandidate]:
    courses: List[ExtractedCourseCandidate] = []
    current_course: Optional[ExtractedCourseCandidate] = None
    current_semester: Optional[str] = None

    for section in sections:
        raw_title = " ".join(section.title.split()).lstrip("#").strip()
        if not raw_title:
            continue

        desc_prefix = _DESCR_DOC_PREFIX_RE.match(raw_title)
        if desc_prefix:
            raw_title = desc_prefix.group(1).strip()

        explicit_label = _EXPLICIT_COURSE_LABEL_RE.match(raw_title)
        if explicit_label:
            raw_title = explicit_label.group(1).strip()

        sem_only = _detect_semester(raw_title)
        if sem_only and len(raw_title) <= 45 and not _COURSE_CODE_PREFIX_RE.match(raw_title):
            current_semester = sem_only
            content = section.content.strip()
            if current_course is not None and content:
                if current_course.semester is None:
                    current_course.semester = current_semester
                metrics = _extract_inline_course_metrics(content)
                for field_name in ("credits", "hours_total", "hours_lecture", "hours_td_tp", "grade", "grade_scale", "grade_raw"):
                    if getattr(current_course, field_name) is None and metrics[field_name] is not None:
                        setattr(current_course, field_name, metrics[field_name])
                for comp_match in re.finditer(
                    r"(?:comp[eé]tences?|objectifs?)\s*[:\-]\s*(.+)",
                    content,
                    flags=re.IGNORECASE,
                ):
                    existing = {c.lower() for c in current_course.competencies}
                    for comp in _split_competencies(comp_match.group(1)):
                        if comp.lower() not in existing:
                            existing.add(comp.lower())
                            current_course.competencies.append(comp)
                if not current_course.description:
                    current_course.description = content[:3500]
            continue

        if _SUBSECTION_TITLE_RE.match(raw_title) and current_course is not None:
            content = section.content.strip()
            if content:
                metrics = _extract_inline_course_metrics(content)
                for field_name in ("credits", "hours_total", "hours_lecture", "hours_td_tp"):
                    if getattr(current_course, field_name) is None and metrics[field_name] is not None:
                        setattr(current_course, field_name, metrics[field_name])
                if "competence" in _normalize_header(raw_title) or "objectif" in _normalize_header(raw_title):
                    existing = {c.lower() for c in current_course.competencies}
                    for comp in _split_competencies(content):
                        if comp.lower() not in existing:
                            existing.add(comp.lower())
                            current_course.competencies.append(comp)
                elif not current_course.description:
                    current_course.description = content[:3500]
                else:
                    current_course.description = f"{current_course.description}\n\n{content}"[:3500]
            continue

        if _is_generic_doc_header(raw_title):
            continue

        code, clean_title = _split_code_and_title(raw_title)
        if not clean_title:
            continue

        content = section.content.strip()
        metrics = _extract_inline_course_metrics(f"{raw_title}\n{content}")
        competencies: List[str] = []
        for comp_match in re.finditer(
            r"(?:comp[eé]tences?|objectifs?)\s*[:\-]\s*(.+)",
            content,
            flags=re.IGNORECASE,
        ):
            competencies.extend(_split_competencies(comp_match.group(1)))

        description: Optional[str] = content[:3500] if content else None
        if content or code or any(v is not None for v in metrics.values()):
            course = ExtractedCourseCandidate(
                title=clean_title[:255],
                code=code,
                semester=current_semester,
                academic_year=default_year,
                credits=metrics["credits"],
                hours_total=metrics["hours_total"],
                hours_lecture=metrics["hours_lecture"],
                hours_td_tp=metrics["hours_td_tp"],
                grade=metrics["grade"],
                grade_scale=metrics["grade_scale"],
                grade_raw=metrics["grade_raw"],
                description=description,
                competencies=competencies,
                extraction_confidence=0.82 if (code or content) else 0.65,
            )
            courses.append(course)
            current_course = course

    return courses


def _merge_course_candidates(candidates: List[ExtractedCourseCandidate]) -> List[ExtractedCourseCandidate]:
    merged: List[ExtractedCourseCandidate] = []
    by_key: Dict[str, ExtractedCourseCandidate] = {}

    for item in candidates:
        norm_title = _normalize_header(item.title)
        if not norm_title:
            continue
        key = f"{(item.code or '').lower()}::{norm_title}"
        if key not in by_key:
            # Also match by title when one item lacks a code.
            title_match = next(
                (existing for existing in merged if _normalize_header(existing.title) == norm_title),
                None,
            )
            if title_match is None or (item.code and title_match.code and item.code.lower() != title_match.code.lower()):
                by_key[key] = item
                merged.append(item)
                continue
            target = title_match
        else:
            target = by_key[key]

        if not target.code and item.code:
            target.code = item.code
        for field_name in (
            "semester",
            "academic_year",
            "credits",
            "hours_total",
            "hours_lecture",
            "hours_td_tp",
            "grade",
            "grade_scale",
            "grade_raw",
            "description",
        ):
            if getattr(target, field_name) is None and getattr(item, field_name) is not None:
                setattr(target, field_name, getattr(item, field_name))
        if item.competencies:
            seen = {c.lower() for c in target.competencies}
            for comp in item.competencies:
                if comp.lower() not in seen:
                    seen.add(comp.lower())
                    target.competencies.append(comp)
        target.extraction_confidence = max(target.extraction_confidence, item.extraction_confidence)

    return merged


def extract_equivalence_data(
    extraction: ExtractionResult,
    document_kind: str,
) -> EquivalenceExtractionBundle:
    """Extract metadata and candidate courses from an extracted transcript or syllabus."""
    metadata = _extract_document_metadata(extraction)
    default_year = metadata.get("detected_academic_year")

    candidates: List[ExtractedCourseCandidate] = []
    table_line_signatures: set[str] = set()
    for table in extraction.tables:
        table_courses = _extract_courses_from_table(table, default_year)
        candidates.extend(table_courses)
        if table_courses:
            for row in table.rows:
                sig = " ".join(" | ".join(cell for cell in row if cell).split())
                if sig:
                    table_line_signatures.add(sig)

    if document_kind == "COURSE_DESCRIPTION":
        candidates.extend(_extract_courses_from_sections(extraction.sections, default_year))
        candidates.extend(_extract_courses_from_lines(extraction, default_year, skip_lines=table_line_signatures))
    else:
        # Transcripts prioritize tables first, then structured non-table text lines as fallback.
        candidates.extend(_extract_courses_from_lines(extraction, default_year, skip_lines=table_line_signatures))

    merged = _merge_course_candidates(candidates)
    return EquivalenceExtractionBundle(metadata=metadata, courses=merged)
