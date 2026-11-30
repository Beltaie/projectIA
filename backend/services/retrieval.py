"""Recherche hybride BM25 + dense + fusion RRF (SA-51).

BM25 couvre le vocabulaire exact (noms de programmes, tarifs, codes),
la recherche dense (cosinus sur pgvector) couvre le sens. La fusion
Reciprocal Rank Fusion combine les deux classements sans dépendre
d'une calibration de scores.
"""

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.catalog import Institution
from models.document import Document, DocumentChunk, DocumentVersion
from services.embedding_service import EmbeddingProvider
from services.text_normalization import expand_for_retrieval, normalize_text, tokenize

RRF_K = 60


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    document_title: str
    institution_code: str
    source_type: str
    version_number: int
    chunk_index: int
    content: str
    page_number: Optional[int]
    score: float
    bm25_rank: Optional[int] = None
    dense_rank: Optional[int] = None


class BM25:
    def __init__(self, corpus_tokens: List[List[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus = corpus_tokens
        self.n = len(corpus_tokens)
        self.avgdl = (sum(len(doc) for doc in corpus_tokens) / self.n) if self.n else 0.0
        self.df = {}
        for doc in corpus_tokens:
            for term in set(doc):
                self.df[term] = self.df.get(term, 0) + 1

    def score(self, query_tokens: Sequence[str]) -> List[float]:
        scores = [0.0] * self.n
        for term in query_tokens:
            df = self.df.get(term, 0)
            if not df:
                continue
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            for index, doc in enumerate(self.corpus):
                tf = doc.count(term)
                if not tf:
                    continue
                dl = len(doc)
                denominator = tf + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1.0))
                scores[index] += idf * (tf * (self.k1 + 1)) / denominator
        return scores


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
    norm_b = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (norm_a * norm_b)


def _load_candidates(
    db: Session, institution_id: Optional[int], source_type: Optional[str], limit: int
) -> List[Tuple[DocumentChunk, Document, str, int]]:
    stmt = (
        select(DocumentChunk, Document, Institution.code, DocumentVersion.version_number)
        .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .join(Institution, Document.institution_id == Institution.id)
        .where(DocumentVersion.is_active.is_(True))
        .order_by(DocumentChunk.id)
        .limit(limit)
    )
    if institution_id is not None:
        stmt = stmt.where(Document.institution_id == institution_id)
    if source_type is not None:
        stmt = stmt.where(Document.source_type == source_type)
    return [tuple(row) for row in db.execute(stmt).all()]


def retrieve(
    db: Session,
    query: str,
    provider: EmbeddingProvider,
    k: int = 5,
    institution_id: Optional[int] = None,
    source_type: Optional[str] = None,
    methods: Sequence[str] = ("bm25", "dense"),
    use_normalization: bool = True,
    rrf_k: int = RRF_K,
    candidate_limit: int = 500,
) -> List[RetrievedChunk]:
    candidates = _load_candidates(db, institution_id, source_type, candidate_limit)
    if not candidates:
        return []
    query_text = expand_for_retrieval(query) if use_normalization else query.lower().strip()
    pool = max(k * 4, 10)

    bm25_order: List[int] = []
    if "bm25" in methods:
        index = BM25([tokenize(chunk.content) for chunk, _, _, _ in candidates])
        scores = index.score(tokenize(query_text))
        bm25_order = [i for i in sorted(range(len(candidates)), key=lambda i: -scores[i]) if scores[i] > 0][:pool]

    dense_order: List[int] = []
    if "dense" in methods:
        query_vector = provider.embed([query_text])[0]
        similarities = [_cosine(query_vector, chunk.vecteur) for chunk, _, _, _ in candidates]
        dense_order = sorted(range(len(candidates)), key=lambda i: -similarities[i])[:pool]

    fused = {}
    for order, field in ((bm25_order, "bm25_rank"), (dense_order, "dense_rank")):
        for rank, index in enumerate(order):
            entry = fused.setdefault(index, {"score": 0.0, "bm25_rank": None, "dense_rank": None})
            entry[field] = rank + 1
            entry["score"] += 1.0 / (rrf_k + rank + 1)

    if not fused:
        return []
    ranked = sorted(fused.items(), key=lambda item: -item[1]["score"])[:k]
    results = []
    for index, entry in ranked:
        chunk, document, code, version_number = candidates[index]
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=document.id,
                document_title=document.title,
                institution_code=code,
                source_type=document.source_type,
                version_number=version_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                page_number=chunk.page_number,
                score=entry["score"],
                bm25_rank=entry["bm25_rank"],
                dense_rank=entry["dense_rank"],
            )
        )
    return results
