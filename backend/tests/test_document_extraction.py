"""Tests for structured text extraction and readability diagnostics (SA-44 / SA-70 prerequisite)."""

import fitz
import pytest
from docx import Document as DocxDocument

from services.document_extraction import ExtractionError, extract_document, extract_pages


def _make_pdf_with_heading_and_table(path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 60), "Releve de Notes Officiel", fontsize=18)
    page.insert_text((72, 95), "Semestre 1 : Tronc Commun", fontsize=13)
    page.insert_text((72, 125), "Matiere : Algorithmique avancee - Note : 16.5/20", fontsize=10)

    # Draw a simple 2x3 bordered grid so PyMuPDF find_tables() detects a structured table.
    x0, y0, col_w, row_h = 72, 160, 140, 25
    for r in range(3):
        page.draw_line((x0, y0 + r * row_h), (x0 + 3 * col_w, y0 + r * row_h))
    for c in range(4):
        page.draw_line((x0 + c * col_w, y0), (x0 + c * col_w, y0 + 2 * row_h))

    headers = ["Code", "Intitule", "Credits"]
    row = ["INF101", "Bases de donnees", "5"]
    for idx, val in enumerate(headers):
        page.insert_text((x0 + idx * col_w + 6, y0 + 17), val, fontsize=10)
    for idx, val in enumerate(row):
        page.insert_text((x0 + idx * col_w + 6, y0 + row_h + 17), val, fontsize=10)

    doc.save(str(path))
    doc.close()


def _make_blank_image_pixmap():
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 12, 12), False)
    pix.clear_with(255)
    return pix


def test_extract_docx_preserves_headings_sections_and_tables(tmp_path):
    docx_path = tmp_path / "releve.docx"
    doc = DocxDocument()
    doc.add_heading("Relevé de notes L3", level=1)
    doc.add_heading("Semestre 1", level=2)
    doc.add_paragraph("Année universitaire 2025/2026")
    table = doc.add_table(rows=2, cols=3)
    table.rows[0].cells[0].text = "Matière"
    table.rows[0].cells[1].text = "Note"
    table.rows[0].cells[2].text = "Crédits"
    table.rows[1].cells[0].text = "Algorithmique"
    table.rows[1].cells[1].text = "15.5"
    table.rows[1].cells[2].text = "6"
    doc.save(str(docx_path))

    result = extract_document(docx_path)
    assert result.file_type == "docx"
    assert result.status == "complete"
    assert result.warnings == []
    assert [section.title for section in result.sections] == ["Relevé de notes L3", "Semestre 1"]
    assert [section.level for section in result.sections] == [1, 2]
    assert "Algorithmique" in result.sections[1].content

    assert len(result.tables) == 1
    assert result.tables[0].headers == ["Matière", "Note", "Crédits"]
    assert result.tables[0].data_rows == [["Algorithmique", "15.5", "6"]]

    # Backward-compatible extract_pages() also exposes table content for chunking/indexing.
    pages = extract_pages(docx_path)
    assert len(pages) == 1
    assert "Algorithmique | 15.5 | 6" in pages[0].text


def test_extract_pdf_preserves_sections_and_tables(tmp_path):
    pdf_path = tmp_path / "descriptif.pdf"
    _make_pdf_with_heading_and_table(pdf_path)

    result = extract_document(pdf_path)
    assert result.file_type == "pdf"
    assert result.status == "complete"
    assert result.unreadable_pages == []
    assert len(result.pages) == 1
    assert any("Releve de Notes Officiel" in section.title for section in result.sections)
    assert result.tables
    assert any("INF101" in cell for row in result.tables[0].rows for cell in row)


def test_extract_rejects_empty_scanned_and_encrypted_pdfs(tmp_path):
    zero_pdf = tmp_path / "zero.pdf"
    zero_pdf.write_bytes(b"")
    with pytest.raises(ExtractionError) as exc_zero:
        extract_document(zero_pdf)
    assert exc_zero.value.code == "empty_document"

    blank_pdf = tmp_path / "blank.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(blank_pdf))
    doc.close()
    with pytest.raises(ExtractionError) as exc_blank:
        extract_document(blank_pdf)
    assert exc_blank.value.code == "empty_document"

    scanned_pdf = tmp_path / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(40, 40, 200, 200), pixmap=_make_blank_image_pixmap())
    doc.save(str(scanned_pdf))
    doc.close()
    with pytest.raises(ExtractionError) as exc_scan:
        extract_document(scanned_pdf)
    assert exc_scan.value.code == "unreadable_scanned_pdf"

    locked_pdf = tmp_path / "locked.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Document confidentiel")
    doc.save(
        str(locked_pdf),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        user_pw="secret",
        owner_pw="owner",
    )
    doc.close()
    with pytest.raises(ExtractionError) as exc_locked:
        extract_document(locked_pdf)
    assert exc_locked.value.code == "encrypted_pdf"


def test_extract_signals_incomplete_extraction_when_page_is_scanned(tmp_path):
    mixed_pdf = tmp_path / "mixed.pdf"
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Semestre 1\nMathematiques appliquees : 14/20")
    p2 = doc.new_page()
    p2.insert_image(fitz.Rect(50, 50, 180, 180), pixmap=_make_blank_image_pixmap())
    doc.save(str(mixed_pdf))
    doc.close()

    result = extract_document(mixed_pdf)
    assert result.status == "incomplete"
    assert result.unreadable_pages == [2]
    assert result.warnings
    assert result.pages[0].is_readable is True
    assert result.pages[1].is_readable is False
    assert result.pages[1].has_images is True
    assert "Mathematiques appliquees" in result.full_text
