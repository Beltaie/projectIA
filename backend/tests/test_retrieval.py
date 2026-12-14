"""Tests for query normalization and hybrid retrieval (SA-51)."""

from uuid import uuid4

import pytest

from models.catalog import Institution
from models.document import Document, DocumentChunk, DocumentVersion
from services.embedding_service import MockEmbeddingProvider
from services.retrieval import retrieve
from services.text_normalization import extract_entities, normalize_arabizi, normalize_text, tokenize

FRAIS = "Les frais de scolarité de la licence informatique sont de 3500 TND par an."
CALENDRIER = "Le calendrier des examens de la session de janvier est publié officiellement."
ADMISSION = "Conditions d'admission: baccalauréat avec une moyenne minimale exigée."
ANCIEN = "Ancienne version: les frais étaient de 3000 TND."


@pytest.fixture
def corpus(db):
    provider = MockEmbeddingProvider()
    inst_a = Institution(code=f"A{uuid4().hex[:5].upper()}", name_fr="Inst A")
    inst_b = Institution(code=f"B{uuid4().hex[:5].upper()}", name_fr="Inst B")
    db.add_all([inst_a, inst_b])
    db.flush()
    doc_a = Document(title="Tarifs officiels", institution_id=inst_a.id, source_type="TARIFS")
    doc_b = Document(title="Règlement d'admission", institution_id=inst_b.id, source_type="REGLEMENT")
    db.add_all([doc_a, doc_b])
    db.flush()
    ver_a = DocumentVersion(document=doc_a, file_path="a.pdf", version_number=2, is_active=True)
    ver_a_old = DocumentVersion(document=doc_a, file_path="a_old.pdf", version_number=1, is_active=False)
    ver_b = DocumentVersion(document=doc_b, file_path="b.pdf", version_number=1, is_active=True)
    db.add_all([ver_a, ver_a_old, ver_b])
    db.flush()
    specs = [(ver_a, FRAIS, 1), (ver_a, CALENDRIER, 2), (ver_b, ADMISSION, 1), (ver_a_old, ANCIEN, 1)]
    vectors = provider.embed([content for _, content, _ in specs])
    index_per_version = {}
    chunk_ids = []
    for (version, content, page), vector in zip(specs, vectors):
        index = index_per_version.get(version.id, 0)
        index_per_version[version.id] = index + 1
        chunk = DocumentChunk(
            document_version_id=version.id, chunk_index=index, content=content, page_number=page, vecteur=vector
        )
        db.add(chunk)
        chunk_ids.append(chunk)
    db.commit()
    chunk_ids = [chunk.id for chunk in chunk_ids]
    yield {"inst_a": inst_a, "inst_b": inst_b, "doc_a": doc_a, "doc_b": doc_b}
    db.query(DocumentChunk).filter(DocumentChunk.id.in_(chunk_ids)).delete(synchronize_session=False)
    db.query(DocumentVersion).filter(DocumentVersion.id.in_([ver_a.id, ver_a_old.id, ver_b.id])).delete(
        synchronize_session=False
    )
    db.query(Document).filter(Document.id.in_([doc_a.id, doc_b.id])).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_a.id, inst_b.id])).delete(synchronize_session=False)
    db.commit()


def test_normalization_maps_arabizi_but_preserves_numbers():
    assert normalize_arabizi("9addech") == "قaddech"
    normalized = normalize_text("9addech frais 2027 3500 TND")
    assert "قaddech" in normalized
    assert "2027" in normalized and "3500" in normalized
    assert tokenize("les frais de scolarité") == ["frais", "scolarité"]


def test_bm25_only_ranks_exact_terms(db, corpus):
    results = retrieve(db, "frais scolarité 3500", MockEmbeddingProvider(), methods=("bm25",))
    assert results
    assert results[0].content == FRAIS
    assert all(result.bm25_rank is not None and result.dense_rank is None for result in results)


def test_dense_only_uses_token_overlap(db, corpus):
    results = retrieve(db, "frais de scolarité licence informatique", MockEmbeddingProvider(), methods=("dense",))
    assert results
    assert results[0].content == FRAIS
    assert all(result.dense_rank is not None and result.bm25_rank is None for result in results)


def test_hybrid_fusion_dedupes_and_ranks(db, corpus):
    results = retrieve(db, "frais scolarité", MockEmbeddingProvider(), methods=("bm25", "dense"))
    assert results[0].content == FRAIS
    assert results[0].bm25_rank == 1 and results[0].dense_rank == 1
    assert len({result.chunk_id for result in results}) == len(results)
    scores = [result.score for result in results]
    assert scores == sorted(scores, reverse=True)


def test_inactive_version_chunks_are_not_searchable(db, corpus):
    results = retrieve(db, "ancienne version 3000 TND", MockEmbeddingProvider(), methods=("bm25",))
    assert all("3000" not in result.content for result in results)


def test_institution_filter(db, corpus):
    results = retrieve(
        db, "frais admission calendrier", MockEmbeddingProvider(), institution_id=corpus["inst_b"].id
    )
    assert results
    assert all(result.institution_code == corpus["inst_b"].code for result in results)
    assert results[0].content == ADMISSION


def test_search_api_returns_citations(client, corpus):
    response = client.post("/api/rag/search", json={"query": "frais de scolarité", "limit": 3})
    assert response.status_code == 200
    body = response.json()
    assert body["normalized_query"]
    top = body["results"][0]
    assert top["document_title"] == "Tarifs officiels"
    assert top["institution_code"] == corpus["inst_a"].code
    assert top["page_number"] == 1
    assert top["source_type"] == "TARIFS"


def test_derja_query_needs_normalization_to_hit(db, corpus):
    derja_query = "imta tebda el imtihanet mta3 جانفي ?"

    results = retrieve(db, derja_query, MockEmbeddingProvider(), k=3)
    assert results[0].content == CALENDRIER

    without = retrieve(db, derja_query, MockEmbeddingProvider(), k=3, use_normalization=False)
    assert not without or without[0].content != CALENDRIER


def test_intent_equivalence_derja_original_vs_english_paraphrase(db, corpus):
    derja = retrieve(db, "9addech les frais mta3 licence informatique ?", MockEmbeddingProvider(), k=3)
    english = retrieve(
        db,
        "how much are the tuition fees for the informatique licence ?",
        MockEmbeddingProvider(),
        k=3,
    )
    assert derja[0].content == english[0].content == FRAIS


def test_extract_entities_finds_institutions_programs_years_amounts():
    entities = extract_entities("9addech les frais mta3 GLID à l'IIT en 2026/2027 ? 3500 TND")
    assert "GLID" in entities["programs"]
    assert "IIT" in entities["institutions"]
    assert "2026/2027" in entities["years"]
    assert "3500 TND" in entities["amounts"]


def test_search_api_exposes_expanded_query_and_entities(client, corpus):
    response = client.post("/api/rag/search", json={"query": "9addech les frais mta3 GLID ?", "limit": 3})
    assert response.status_code == 200
    body = response.json()
    assert "combien" in body["expanded_query"] and "glid" in body["expanded_query"]
    assert "GLID" in body["entities"]["programs"]
    assert body["results"][0]["document_title"] == "Tarifs officiels"
