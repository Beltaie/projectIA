"""Text extraction for official documents (SA-43): PDF and DOCX sources."""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import fitz
from docx import Document as DocxDocument


@dataclass
class ExtractedPage:
    page_number: Optional[int]
    text: str


class ExtractionError(Exception):
    pass


def _extract_pdf(path: Path) -> List[ExtractedPage]:
    pages = []
    with fitz.open(path) as pdf:
        for index in range(pdf.page_count):
            pages.append(ExtractedPage(page_number=index + 1, text=pdf[index].get_text("text")))
    return pages


def _extract_docx(path: Path) -> List[ExtractedPage]:
    document = DocxDocument(str(path))
    text = "\n\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())
    return [ExtractedPage(page_number=None, text=text)]


def extract_pages(path: Path) -> List[ExtractedPage]:
    path = Path(path)
    if not path.exists():
        raise ExtractionError(f"Fichier introuvable: {path}")
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            return _extract_pdf(path)
        if suffix == ".docx":
            return _extract_docx(path)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Extraction impossible pour {path.name}: {exc}") from exc
    raise ExtractionError(f"Format non supporté: {suffix}")
