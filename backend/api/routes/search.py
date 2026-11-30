from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from schemas.search import ChunkSearchResult, SearchRequest, SearchResponse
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
