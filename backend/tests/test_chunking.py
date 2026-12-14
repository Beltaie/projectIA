"""Tests for text extraction (PDF/DOCX) and chunking (SA-43)."""

import pytest
import fitz
from docx import Document as DocxDocument

from services.chunking import chunk_pages, preprocess_text
from services.document_extraction import ExtractedPage, ExtractionError, extract_pages


def _make_pdf(path, pages_text):
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        y = 72
        for line in text.split("\n"):
            page.insert_text((72, y), line)
            y += 20
    doc.save(str(path))
    doc.close()


def _make_docx(path, paragraphs):
    doc = DocxDocument()
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
    doc.save(str(path))


def test_extract_pdf_pages(tmp_path):
    pdf = tmp_path / "reglement.pdf"
    _make_pdf(pdf, ["Article 1\nLes examens sont obligatoires.", "Article 2\nSessions en janvier."])
    pages = extract_pages(pdf)
    assert [p.page_number for p in pages] == [1, 2]
    assert "Article 1" in pages[0].text
    assert "Article 2" in pages[1].text


def test_extract_docx_single_page(tmp_path):
    docx = tmp_path / "brochure.docx"
    _make_docx(docx, ["Présentation", "Programme licence informatique."])
    pages = extract_pages(docx)
    assert len(pages) == 1
    assert pages[0].page_number is None
    assert "Présentation" in pages[0].text
    assert "Programme licence informatique." in pages[0].text


def test_extract_rejects_unknown_format_and_missing_file(tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("hello", encoding="utf-8")
    with pytest.raises(ExtractionError):
        extract_pages(notes)
    with pytest.raises(ExtractionError):
        extract_pages(tmp_path / "absent.pdf")


def test_preprocess_text_normalizes_whitespace():
    raw = "  Titre   officiel  \r\n\n\n\n  Ligne   deux  \n\n\nFin  "
    assert preprocess_text(raw) == "Titre officiel\n\nLigne deux\n\nFin"


def test_chunking_respects_size_and_overlap():
    paragraphs = [f"Paragraphe {i}: " + "contenu académique " * 40 for i in range(6)]
    pages = [ExtractedPage(page_number=1, text="\n\n".join(paragraphs))]
    chunks = chunk_pages(pages, chunk_size=1000, chunk_overlap=100)

    assert len(chunks) > 1
    assert all(len(chunk.content) <= 1000 for chunk in chunks)
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk.page_number == 1 for chunk in chunks)

    head = chunks[1].content.split("\n\n")[0]
    assert head and chunks[0].content.endswith(head)


def test_chunking_hard_splits_long_paragraph():
    paragraph = " ".join(f"mot{i}" for i in range(3000))
    expected = preprocess_text(paragraph)
    pages = [ExtractedPage(page_number=2, text=paragraph)]
    chunks = chunk_pages(pages, chunk_size=1200, chunk_overlap=200)

    assert len(chunks) >= 3
    assert all(len(chunk.content) <= 1200 for chunk in chunks)
    assert chunks[0].content == expected[:1200]
    assert chunks[1].content == expected[1000:2200]
    assert all(chunk.page_number == 2 for chunk in chunks)


def test_chunking_skips_empty_pages_and_keeps_page_numbers():
    pages = [
        ExtractedPage(page_number=1, text="   \n\n  "),
        ExtractedPage(page_number=2, text="Contenu de la page deux."),
    ]
    chunks = chunk_pages(pages)
    assert len(chunks) == 1
    assert chunks[0].page_number == 2
    assert chunks[0].content == "Contenu de la page deux."


def test_chunking_rejects_invalid_overlap():
    with pytest.raises(ValueError):
        chunk_pages([ExtractedPage(page_number=1, text="texte")], chunk_size=100, chunk_overlap=100)


def test_chunking_end_to_end_on_generated_pdf(tmp_path):
    pdf = tmp_path / "catalogue.pdf"
    _make_pdf(pdf, ["Chapitre 1\n" + "Conditions d'admission. " * 60, "Chapitre 2\nFrais de scolarité."])
    chunks = chunk_pages(extract_pages(pdf), chunk_size=800, chunk_overlap=100)
    assert chunks
    assert chunks[0].page_number == 1
    assert chunks[-1].page_number == 2
    assert all(chunk.content for chunk in chunks)
