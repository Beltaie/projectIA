"""Tests de la génération de réponse groundée (SA-52)."""

import re
from uuid import uuid4

import pytest

from models.catalog import Institution
from models.document import Document, DocumentChunk, DocumentVersion
from services.answer_service import grounded_answer
from services.embedding_service import MockEmbeddingProvider

FRAIS = "Les frais de scolarité de la licence informatique sont de 3500 TND par an."
ADMISSION = "Conditions d'admission: baccalauréat avec une moyenne minimale exigée."


@pytest.fixture
def answer_corpus(db):
    provider = MockEmbeddingProvider()
    inst = Institution(code=f"A{uuid4().hex[:5].upper()}", name_fr="Inst A")
    db.add(inst)
    db.flush()
    doc = Document(title="Tarifs officiels", institution_id=inst.id, source_type="TARIFS")
    db.add(doc)
    db.flush()
    version = DocumentVersion(document=doc, file_path="a.pdf", version_number=1, is_active=True)
    db.add(version)
    db.flush()
    vectors = provider.embed([FRAIS, ADMISSION])
    for index, (content, vector) in enumerate(zip((FRAIS, ADMISSION), vectors)):
        db.add(
            DocumentChunk(
                document_version_id=version.id,
                chunk_index=index,
                content=content,
                page_number=index + 1,
                vecteur=vector,
            )
        )
    db.commit()
    yield {"doc": doc}
    db.query(DocumentChunk).filter(DocumentChunk.document_version_id == version.id).delete(
        synchronize_session=False
    )
    db.query(DocumentVersion).filter(DocumentVersion.id == version.id).delete(synchronize_session=False)
    db.query(Document).filter(Document.id == doc.id).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id == inst.id).delete(synchronize_session=False)
    db.commit()


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_grounded_answer_cites_official_sources(db, answer_corpus):
    result = grounded_answer(db, "9addech les frais mta3 licence ?", MockEmbeddingProvider())
    assert result.refused is False
    assert result.citations, "une réponse groundée doit citer ses sources"
    assert result.citations[0].document_title == "Tarifs officiels"
    assert result.confidence > 0
    for citation in result.citations:
        assert citation.snippet in result.answer
        assert citation.snippet in (_flat(FRAIS), _flat(ADMISSION))
    assert "Sources :" in result.answer or "المصادر:" in result.answer
    assert "[1]" in result.answer


def test_refusal_when_no_supporting_passage(db, answer_corpus):
    result = grounded_answer(db, "recette de couscous au poulet", MockEmbeddingProvider())
    assert result.refused is True
    assert result.citations == []
    assert result.confidence == 0.0
    assert "Je n'ai pas trouvé d'information fiable" in result.answer


def test_answer_language_follows_query(db, answer_corpus):
    from services.language_detect import TEMPLATES, detect_language

    assert detect_language("9addech les frais mta3 licence ?") == "ar"
    assert detect_language("how much are the tuition fees?") == "en"
    assert detect_language("学费多少钱?") == "zh"
    assert detect_language("شحال المصاريف?") == "ar"
    assert detect_language("combien coûtent les frais ?") == "fr"

    arabizi = grounded_answer(db, "9addech les frais mta3 licence ?", MockEmbeddingProvider())
    assert arabizi.language == "ar"
    assert arabizi.answer.startswith(TEMPLATES["ar"]["intro"])

    english = grounded_answer(db, "how much are the tuition fees for the licence?", MockEmbeddingProvider())
    assert english.language == "en"
    assert english.answer.startswith(TEMPLATES["en"]["intro"])

    chinese = grounded_answer(db, "学费多少钱?", MockEmbeddingProvider())
    assert chinese.language == "zh"
    assert chinese.refused is True
    assert chinese.answer == TEMPLATES["zh"]["refusal"]


def test_answer_is_verbatim_grounded(db, answer_corpus):
    """Chaque extrait de la réponse provient verbatim du passage cité correspondant."""
    result = grounded_answer(db, "frais scolarité 3500", MockEmbeddingProvider())
    bullets = re.findall(r"^- (.+) \[(\d+)\]$", result.answer, re.M)
    assert bullets
    for text, index in bullets:
        citation = result.citations[int(index) - 1]
        assert _flat(text) == _flat(citation.snippet)


def test_answer_endpoint_returns_citations(client, db, answer_corpus):
    response = client.post("/api/rag/answer", json={"query": "combien frais scolarité ?"})
    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is False
    assert body["citations"]
    assert body["expanded_query"]

    refusal = client.post("/api/rag/answer", json={"query": "recette de couscous au poulet"})
    assert refusal.status_code == 200
    assert refusal.json()["refused"] is True
    assert refusal.json()["citations"] == []
