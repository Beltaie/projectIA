"""Text and structure extraction for official and candidate documents (SA-43 / SA-44).

Supports PDF and DOCX files, preserves headings/sections and table contents
when available, and explicitly signals unreadable files or incomplete
extractions (encrypted PDFs, scanned/image-only pages, empty files, corrupted
character encoding).
"""

import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Literal, Optional, Tuple

import fitz
from docx import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph

_HEADING_STYLE_RE = re.compile(
    r"^(?:heading|titre|title|subtitle|sous-titre)(?:\s*(\d+))?",
    re.IGNORECASE,
)
_STRUCTURAL_HEADING_RE = re.compile(
    r"^(?:(?:article|chapitre|section|titre|partie|semestre|module|ue|ann[eé]e)\b.*|\d+(?:\.\d+){0,2}[\s).:-]+[A-ZÀ-Ÿ].*)$",
    re.IGNORECASE,
)
_CORRUPT_RATIO_ERROR = 0.30


@dataclass
class ExtractedPage:
    page_number: Optional[int]
    text: str
    has_images: bool = False
    is_readable: bool = True
    warnings: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedSection:
    title: str
    level: int
    page_number: Optional[int]
    content: str


@dataclass(frozen=True)
class ExtractedTable:
    page_number: Optional[int]
    headers: List[str]
    rows: List[List[str]]

    @property
    def data_rows(self) -> List[List[str]]:
        if len(self.rows) > 1 and self.headers == self.rows[0]:
            return self.rows[1:]
        return self.rows


@dataclass
class ExtractionResult:
    file_name: str
    file_type: Literal["pdf", "docx"]
    pages: List[ExtractedPage]
    sections: List[ExtractedSection]
    tables: List[ExtractedTable]
    status: Literal["complete", "incomplete"]
    warnings: List[str] = field(default_factory=list)
    unreadable_pages: List[int] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n\n".join(page.text.strip() for page in self.pages if page.text.strip())


class ExtractionError(Exception):
    def __init__(self, message: str, *, code: str = "extraction_error") -> None:
        super().__init__(message)
        self.code = code


def _replacement_char_ratio(text: str) -> float:
    non_ws = [ch for ch in text if not ch.isspace()]
    if not non_ws:
        return 0.0
    bad = sum(1 for ch in non_ws if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\n\r\t"))
    return bad / len(non_ws)


def _format_table_text(rows: List[List[str]]) -> str:
    return "\n".join(" | ".join(cell for cell in row if cell) for row in rows if any(row))


def _heading_level_from_style(style_name: str) -> Optional[int]:
    if not style_name:
        return None
    match = _HEADING_STYLE_RE.match(style_name.strip())
    if not match:
        return None
    lower = style_name.strip().lower()
    if lower.startswith(("subtitle", "sous-titre")):
        return 2
    digits = match.group(1)
    if digits:
        return min(max(int(digits), 1), 6)
    return 1


def _detect_pdf_heading_level(
    line_text: str,
    max_size: float,
    is_bold: bool,
    median_size: float,
) -> Optional[int]:
    cleaned = " ".join(line_text.split())
    if not cleaned or len(cleaned) > 120:
        return None
    if cleaned.endswith((",", ";")):
        return None
    # Reject numeric-only lines (dates, grades, page numbers).
    if re.fullmatch(r"[\d\s/.,:%-]+", cleaned):
        return None

    if median_size > 0 and max_size >= median_size * 1.18:
        return 1 if max_size >= median_size * 1.4 else 2
    if _STRUCTURAL_HEADING_RE.match(cleaned) and len(cleaned.split()) <= 14 and not cleaned.endswith("."):
        return 2
    if is_bold and len(cleaned) <= 90 and len(cleaned.split()) <= 12 and not cleaned.endswith("."):
        return 2
    return None


def _extract_pdf_page_details(page) -> Tuple[str, List[Tuple[str, float, bool]], List[float], List[ExtractedTable], bool]:
    raw_text = page.get_text("text") or ""
    has_images = bool(page.get_images(full=True))

    lines_meta: List[Tuple[str, float, bool]] = []
    font_sizes: List[float] = []
    try:
        page_dict = page.get_text("dict")
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = line.get("spans", [])
                line_text = "".join(str(span.get("text", "")) for span in spans).strip()
                if not line_text:
                    continue
                span_sizes = [
                    float(span["size"])
                    for span in spans
                    if str(span.get("text", "")).strip() and span.get("size")
                ]
                font_sizes.extend(span_sizes)
                is_bold = any(
                    (int(span.get("flags", 0)) & 16)
                    or ("bold" in str(span.get("font", "")).lower())
                    for span in spans
                    if str(span.get("text", "")).strip()
                )
                lines_meta.append((line_text, max(span_sizes) if span_sizes else 0.0, is_bold))
    except Exception:
        lines_meta = [(line.strip(), 0.0, False) for line in raw_text.splitlines() if line.strip()]

    page_tables: List[ExtractedTable] = []
    find_tables = getattr(page, "find_tables", None)
    if callable(find_tables):
        try:
            table_finder = find_tables()
            for tbl in getattr(table_finder, "tables", []):
                extracted_rows = tbl.extract() or []
                cleaned_rows = [
                    [" ".join(str(cell or "").split()) for cell in row]
                    for row in extracted_rows
                ]
                non_empty_rows = [row for row in cleaned_rows if any(row)]
                if non_empty_rows:
                    headers = non_empty_rows[0] if len(non_empty_rows) > 1 else []
                    page_tables.append(
                        ExtractedTable(
                            page_number=page.number + 1,
                            headers=headers,
                            rows=non_empty_rows,
                        )
                    )
        except Exception:
            page_tables = []

    return raw_text, lines_meta, font_sizes, page_tables, has_images


def _build_pdf_sections(
    page_lines_by_number: List[Tuple[int, List[Tuple[str, float, bool]]]],
    median_size: float,
    readable_pages: List[ExtractedPage],
) -> List[ExtractedSection]:
    sections: List[ExtractedSection] = []
    current_title: Optional[str] = None
    current_level: int = 1
    current_page: Optional[int] = None
    current_lines: List[str] = []

    def _flush() -> None:
        if current_title is not None:
            sections.append(
                ExtractedSection(
                    title=current_title,
                    level=current_level,
                    page_number=current_page,
                    content="\n".join(current_lines).strip(),
                )
            )
        elif current_lines:
            sections.append(
                ExtractedSection(
                    title="Introduction",
                    level=1,
                    page_number=current_page,
                    content="\n".join(current_lines).strip(),
                )
            )

    for page_num, lines_meta in page_lines_by_number:
        for line_text, max_size, is_bold in lines_meta:
            heading_level = _detect_pdf_heading_level(line_text, max_size, is_bold, median_size)
            if heading_level is not None:
                _flush()
                current_title = " ".join(line_text.split())
                current_level = heading_level
                current_page = page_num
                current_lines = []
            else:
                if current_page is None:
                    current_page = page_num
                current_lines.append(line_text)

    _flush()
    if not sections and readable_pages:
        first_page = readable_pages[0]
        sections.append(
            ExtractedSection(
                title="Contenu principal",
                level=1,
                page_number=first_page.page_number,
                content="\n\n".join(p.text.strip() for p in readable_pages if p.text.strip()),
            )
        )
    return sections


def _extract_pdf_document(path: Path) -> ExtractionResult:
    if path.stat().st_size == 0:
        raise ExtractionError(f"Fichier PDF vide (0 octet) : {path.name}", code="empty_document")

    pages: List[ExtractedPage] = []
    all_tables: List[ExtractedTable] = []
    warnings: List[str] = []
    unreadable_pages: List[int] = []
    all_font_sizes: List[float] = []
    page_lines_by_number: List[Tuple[int, List[Tuple[str, float, bool]]]] = []
    has_any_images = False
    has_any_corruption = False

    with fitz.open(path) as pdf:
        if getattr(pdf, "needs_pass", False):
            raise ExtractionError(
                f"Document PDF protégé par mot de passe : {path.name}",
                code="encrypted_pdf",
            )
        if pdf.page_count == 0:
            raise ExtractionError(f"Document PDF vide (0 page) : {path.name}", code="empty_document")

        for index in range(pdf.page_count):
            page_num = index + 1
            raw_text, lines_meta, font_sizes, page_tables, has_images = _extract_pdf_page_details(
                pdf[index]
            )
            all_font_sizes.extend(font_sizes)
            all_tables.extend(page_tables)
            if has_images:
                has_any_images = True

            page_text = raw_text
            if not page_text.strip() and page_tables:
                page_text = "\n\n".join(_format_table_text(t.rows) for t in page_tables)

            page_warnings: List[str] = []
            is_readable = True
            corrupt_ratio = _replacement_char_ratio(page_text)

            if corrupt_ratio >= _CORRUPT_RATIO_ERROR:
                has_any_corruption = True
                is_readable = False
                unreadable_pages.append(page_num)
                msg = f"Page {page_num} illisible : encodage de caractères corrompu."
                page_warnings.append(msg)
                warnings.append(msg)
            elif corrupt_ratio > 0.0:
                has_any_corruption = True
                msg = f"Page {page_num} : caractères partiellement illisibles détectés."
                page_warnings.append(msg)
                warnings.append(msg)
            elif not page_text.strip() and not page_tables:
                is_readable = False
                unreadable_pages.append(page_num)
                msg = (
                    f"Page {page_num} sans texte extractible (image scannée détectée sans couche texte)."
                    if has_images
                    else f"Page {page_num} vide sans contenu textuel extractible."
                )
                page_warnings.append(msg)
                warnings.append(msg)

            if is_readable and lines_meta:
                page_lines_by_number.append((page_num, lines_meta))

            pages.append(
                ExtractedPage(
                    page_number=page_num,
                    text=page_text,
                    has_images=has_images,
                    is_readable=is_readable,
                    warnings=page_warnings,
                )
            )

    readable_pages = [page for page in pages if page.is_readable and page.text.strip()]
    if not readable_pages and not all_tables:
        if has_any_images:
            raise ExtractionError(
                f"Document PDF scanné ou illisible : aucun texte extractible sur {len(pages)} page(s) "
                "(images détectées sans couche texte/OCR).",
                code="unreadable_scanned_pdf",
            )
        if has_any_corruption:
            raise ExtractionError(
                f"Document PDF illisible : encodage de caractères corrompu dans {path.name}.",
                code="unreadable_corrupted_pdf",
            )
        raise ExtractionError(
            f"Document PDF vide : aucun texte exploitable dans {path.name}.",
            code="empty_document",
        )

    median_size = statistics.median(all_font_sizes) if all_font_sizes else 0.0
    sections = _build_pdf_sections(page_lines_by_number, median_size, readable_pages)
    status: Literal["complete", "incomplete"] = (
        "incomplete" if (unreadable_pages or has_any_corruption) else "complete"
    )

    return ExtractionResult(
        file_name=path.name,
        file_type="pdf",
        pages=pages,
        sections=sections,
        tables=all_tables,
        status=status,
        warnings=warnings,
        unreadable_pages=unreadable_pages,
    )


def _extract_docx_table(table: Table) -> Optional[ExtractedTable]:
    rows: List[List[str]] = []
    for row in table.rows:
        seen_tcs = set()
        cells: List[str] = []
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tcs:
                continue
            seen_tcs.add(tc_id)
            cells.append(" ".join(cell.text.split()))
        if any(cells):
            rows.append(cells)
    if not rows:
        return None
    headers = rows[0] if len(rows) > 1 else []
    return ExtractedTable(page_number=None, headers=headers, rows=rows)


def _extract_docx_document(path: Path) -> ExtractionResult:
    if path.stat().st_size == 0:
        raise ExtractionError(f"Fichier DOCX vide (0 octet) : {path.name}", code="empty_document")

    document = DocxDocument(str(path))
    has_images = len(getattr(document, "inline_shapes", [])) > 0
    parent_proxy = getattr(document, "_body", document)
    body_element = getattr(getattr(document, "element", None), "body", None)

    text_blocks: List[str] = []
    sections: List[ExtractedSection] = []
    tables: List[ExtractedTable] = []

    current_title: Optional[str] = None
    current_level: int = 1
    current_lines: List[str] = []

    def _flush_section() -> None:
        if current_title is not None:
            sections.append(
                ExtractedSection(
                    title=current_title,
                    level=current_level,
                    page_number=None,
                    content="\n".join(current_lines).strip(),
                )
            )
        elif current_lines:
            sections.append(
                ExtractedSection(
                    title="Introduction",
                    level=1,
                    page_number=None,
                    content="\n".join(current_lines).strip(),
                )
            )

    if body_element is not None:
        for child in body_element:
            tag = getattr(child, "tag", "")
            if tag.endswith("}p"):
                para = Paragraph(child, parent_proxy)
                raw = para.text.strip()
                if not raw:
                    continue
                style_name = para.style.name if para.style is not None and para.style.name else ""
                heading_level = _heading_level_from_style(style_name)
                if heading_level is not None:
                    _flush_section()
                    current_title = " ".join(raw.split())
                    current_level = heading_level
                    current_lines = []
                    text_blocks.append(f"{'#' * heading_level} {current_title}")
                else:
                    current_lines.append(raw)
                    text_blocks.append(raw)
            elif tag.endswith("}tbl"):
                table = Table(child, parent_proxy)
                extracted_table = _extract_docx_table(table)
                if extracted_table is not None:
                    tables.append(extracted_table)
                    table_text = _format_table_text(extracted_table.rows)
                    if table_text:
                        current_lines.append(table_text)
                        text_blocks.append(table_text)
    else:
        for para in document.paragraphs:
            raw = para.text.strip()
            if raw:
                current_lines.append(raw)
                text_blocks.append(raw)
        for table in document.tables:
            extracted_table = _extract_docx_table(table)
            if extracted_table is not None:
                tables.append(extracted_table)
                table_text = _format_table_text(extracted_table.rows)
                if table_text:
                    current_lines.append(table_text)
                    text_blocks.append(table_text)

    _flush_section()
    full_text = "\n\n".join(text_blocks)

    if not full_text.strip() and not tables:
        if has_images:
            raise ExtractionError(
                f"Document DOCX illisible : aucune donnée textuelle extractible (images détectées) dans {path.name}.",
                code="unreadable_scanned_docx",
            )
        raise ExtractionError(
            f"Document DOCX vide : aucun texte exploitable dans {path.name}.",
            code="empty_document",
        )

    if len(sections) == 1 and sections[0].title == "Introduction":
        sections = [
            ExtractedSection(
                title="Contenu principal",
                level=1,
                page_number=None,
                content=sections[0].content,
            )
        ]

    warnings: List[str] = []
    status: Literal["complete", "incomplete"] = "complete"
    corrupt_ratio = _replacement_char_ratio(full_text)
    if corrupt_ratio >= _CORRUPT_RATIO_ERROR:
        raise ExtractionError(
            f"Document DOCX illisible : encodage de caractères corrompu dans {path.name}.",
            code="unreadable_corrupted_docx",
        )
    if corrupt_ratio > 0.0:
        status = "incomplete"
        warnings.append("Document DOCX : caractères partiellement illisibles détectés.")

    return ExtractionResult(
        file_name=path.name,
        file_type="docx",
        pages=[
            ExtractedPage(
                page_number=None,
                text=full_text,
                has_images=has_images,
                is_readable=True,
                warnings=list(warnings),
            )
        ],
        sections=sections,
        tables=tables,
        status=status,
        warnings=warnings,
        unreadable_pages=[],
    )


def extract_document(path: Path) -> ExtractionResult:
    """Extract text, sections, tables, and readability diagnostics from PDF or DOCX."""
    path = Path(path)
    if not path.exists() or not path.is_file():
        raise ExtractionError(f"Fichier introuvable: {path}", code="file_not_found")
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            return _extract_pdf_document(path)
        if suffix == ".docx":
            return _extract_docx_document(path)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Extraction impossible pour {path.name}: {exc}", code="unreadable_file") from exc
    raise ExtractionError(f"Format non supporté: {suffix}", code="unsupported_file_type")


def extract_pages(path: Path) -> List[ExtractedPage]:
    """Backward-compatible page extraction helper used by the chunking/sync pipeline."""
    return extract_document(path).pages
