from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    institution_id: Optional[int] = None
    source_type: Optional[str] = None
    limit: int = Field(default=5, ge=1, le=20)


class ChunkSearchResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: int
    document_id: int
    document_title: str
    institution_code: str
    source_type: str
    version_number: int
    chunk_index: int
    content: str
    page_number: Optional[int] = None
    score: float
    bm25_rank: Optional[int] = None
    dense_rank: Optional[int] = None


class SearchResponse(BaseModel):
    query: str
    normalized_query: str
    expanded_query: str = ""
    entities: Dict[str, List[str]] = Field(default_factory=dict)
    results: List[ChunkSearchResult] = Field(default_factory=list)


class AnswerRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=3, ge=1, le=5)
    institution_id: Optional[int] = None
    source_type: Optional[str] = None


class AnswerCitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: int
    document_id: int
    document_title: str
    institution_code: str
    source_type: str
    page_number: Optional[int] = None
    score: float
    snippet: str


class AnswerResponse(BaseModel):
    query: str
    expanded_query: str
    answer: str
    refused: bool
    confidence: float
    language: str = "fr"
    citations: List[AnswerCitationOut] = Field(default_factory=list)
