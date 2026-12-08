"""Génération de réponse groundée, extractive et sans LLM (SA-52).

La réponse est constriquement composée d'extraits verbatim des passages
retrouvés par la recherche hybride (BM25 + dense + RRF, SA-51) plus un
gabarit fixe : aucune information non sourcée n'est produite. Si aucun
passage ne partage de termes utiles avec la requête élargie (bm25_rank
absent), le système REFUSE de répondre plutôt que d'halluciner.

Le contrat (AnswerResponse) est stable : un générateur LLM (tâche ML)
pourra remplacer `_assemble` sans toucher aux routes ni au frontend.
"""

from dataclasses import dataclass, field
from typing import List, Optional

from sqlalchemy.orm import Session

from services.embedding_service import EmbeddingProvider
from services.language_detect import TEMPLATES, detect_language
from services.retrieval import RetrievedChunk, retrieve
from services.text_normalization import expand_for_retrieval

MAX_SNIPPET_CHARS = 300


@dataclass
class AnswerCitation:
    chunk_id: int
    document_id: int
    document_title: str
    institution_code: str
    source_type: str
    page_number: Optional[int]
    score: float
    snippet: str


@dataclass
class GroundedAnswer:
    query: str
    expanded_query: str
    answer: str
    refused: bool
    confidence: float
    language: str = "fr"
    citations: List[AnswerCitation] = field(default_factory=list)


def _snippet(content: str, limit: int = MAX_SNIPPET_CHARS) -> str:
    text = " ".join(content.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = cut.rfind(". ")
    if end > limit // 2:
        return cut[: end + 1].strip()
    return cut.rsplit(" ", 1)[0] + "…"


def _assemble(citations: List[AnswerCitation], language: str) -> str:
    template = TEMPLATES[language]
    lines = [template["intro"]]
    for index, citation in enumerate(citations, start=1):
        lines.append(f"- {citation.snippet} [{index}]")
    lines.append("")
    lines.append(template["sources"])
    for index, citation in enumerate(citations, start=1):
        page = f", p. {citation.page_number}" if citation.page_number is not None else ""
        lines.append(f"[{index}] {citation.document_title} — {citation.institution_code}{page}")
    return "\n".join(lines)


def grounded_answer(
    db: Session,
    query: str,
    provider: EmbeddingProvider,
    k: int = 3,
    institution_id: Optional[int] = None,
    source_type: Optional[str] = None,
) -> GroundedAnswer:
    expanded = expand_for_retrieval(query)
    language = detect_language(query)
    results: List[RetrievedChunk] = retrieve(
        db,
        query,
        provider,
        k=k,
        institution_id=institution_id,
        source_type=source_type,
    )
    supporting = [chunk for chunk in results if chunk.bm25_rank is not None][:k]
    if not supporting:
        return GroundedAnswer(
            query=query,
            expanded_query=expanded,
            answer=TEMPLATES[language]["refusal"],
            refused=True,
            confidence=0.0,
            language=language,
            citations=[],
        )

    citations = [
        AnswerCitation(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            document_title=chunk.document_title,
            institution_code=chunk.institution_code,
            source_type=chunk.source_type,
            page_number=chunk.page_number,
            score=round(chunk.score, 4),
            snippet=_snippet(chunk.content),
        )
        for chunk in supporting
    ]
    return GroundedAnswer(
        query=query,
        expanded_query=expanded,
        answer=_assemble(citations, language),
        refused=False,
        confidence=round(supporting[0].score, 4),
        language=language,
        citations=citations,
    )
