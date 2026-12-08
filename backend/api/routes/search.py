from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from schemas.search import (
    AnswerCitationOut,
    AnswerRequest,
    AnswerResponse,
    ChunkSearchResult,
    SearchRequest,
    SearchResponse,
)
from services.answer_service import grounded_answer
from services.embedding_service import get_embedding_provider
from services.retrieval import retrieve
from services.text_normalization import expand_for_retrieval, extract_entities, normalize_text

router = APIRouter(prefix="/api/rag", tags=["rag"])


@router.post("/search", response_model=SearchResponse)
def search_documents(payload: SearchRequest, db: Session = Depends(get_db)):
    results = retrieve(
        db,
        payload.query,
        get_embedding_provider(),
        k=payload.limit,
        institution_id=payload.institution_id,
        source_type=payload.source_type,
    )
    return SearchResponse(
        query=payload.query,
        normalized_query=normalize_text(payload.query),
        expanded_query=expand_for_retrieval(payload.query),
        entities=extract_entities(payload.query),
        results=[ChunkSearchResult.model_validate(result) for result in results],
    )


@router.post("/answer", response_model=AnswerResponse)
def answer_question(payload: AnswerRequest, db: Session = Depends(get_db)):
    """Réponse groundée (SA-52) : extraits verbatim cités, refus si aucune source."""
    result = grounded_answer(
        db,
        payload.query,
        get_embedding_provider(),
        k=payload.limit,
        institution_id=payload.institution_id,
        source_type=payload.source_type,
    )
    return AnswerResponse(
        query=result.query,
        expanded_query=result.expanded_query,
        answer=result.answer,
        refused=result.refused,
        confidence=result.confidence,
        language=result.language,
        citations=[AnswerCitationOut.model_validate(citation) for citation in result.citations],
    )
