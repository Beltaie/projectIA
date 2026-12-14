"""Preprocessing and chunking of extracted document text (SA-43)."""

import re
from dataclasses import dataclass
from typing import List, Optional

from services.document_extraction import ExtractedPage

DEFAULT_CHUNK_SIZE = 1200
DEFAULT_CHUNK_OVERLAP = 200


@dataclass
class TextChunk:
    chunk_index: int
    content: str
    page_number: Optional[int]


def preprocess_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    lines = [line.strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_long_paragraph(paragraph: str, size: int, overlap: int) -> List[str]:
    pieces = []
    start = 0
    while start < len(paragraph):
        end = min(start + size, len(paragraph))
        pieces.append(paragraph[start:end])
        start = end - overlap if end < len(paragraph) else end
    return [piece for piece in pieces if piece.strip()]


def _overlap_prefix(previous: str, overlap: int) -> str:
    if overlap <= 0 or not previous:
        return ""
    tail = previous[-overlap:]
    if " " in tail:
        tail = tail.split(" ", 1)[1]
    return tail


def chunk_pages(
    pages: List[ExtractedPage],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> List[TextChunk]:
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    chunks: List[TextChunk] = []
    for page in pages:
        text = preprocess_text(page.text)
        if not text:
            continue
        buffer = ""
        buffer_start_page = page.page_number
        previous_content = ""
        for paragraph in text.split("\n\n"):
            if len(paragraph) > chunk_size:
                if buffer:
                    chunks.append(TextChunk(len(chunks), buffer.strip(), buffer_start_page))
                    previous_content = buffer
                    buffer = ""
                for piece in _split_long_paragraph(paragraph, chunk_size, chunk_overlap):
                    chunks.append(TextChunk(len(chunks), piece, page.page_number))
                    previous_content = piece
                continue
            candidate = f"{buffer}\n\n{paragraph}" if buffer else paragraph
            if len(candidate) <= chunk_size:
                if not buffer:
                    buffer_start_page = page.page_number
                buffer = candidate
                continue
            chunks.append(TextChunk(len(chunks), buffer.strip(), buffer_start_page))
            previous_content = buffer
            prefix = _overlap_prefix(previous_content, chunk_overlap)
            buffer = f"{prefix}\n\n{paragraph}" if prefix else paragraph
            buffer_start_page = page.page_number
        if buffer.strip():
            chunks.append(TextChunk(len(chunks), buffer.strip(), buffer_start_page))
    return chunks
