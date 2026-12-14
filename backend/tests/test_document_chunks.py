"""Tests for the DocumentChunk model and its pgvector column (SA-43/SA-47)."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from models.catalog import Institution
from models.document import EMBEDDING_DIM, Document, DocumentChunk, DocumentVersion


@pytest.fixture
def version(db):
    inst = Institution(code=f"T{uuid4().hex[:6].upper()}", name_fr="Institution de test")
    db.add(inst)
    db.flush()
    doc = Document(title="Règlement", institution_id=inst.id, source_type="REGLEMENT")
    ver = DocumentVersion(document=doc, file_path="reglement.pdf", version_number=1, is_active=True)
    db.add_all([doc, ver])
    db.flush()
    yield ver
    db.query(DocumentChunk).filter_by(document_version_id=ver.id).delete(synchronize_session=False)
    db.query(DocumentVersion).filter_by(id=ver.id).delete(synchronize_session=False)
    db.query(Document).filter_by(id=doc.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def _vector(seed_value: float) -> list:
    return [seed_value] * EMBEDDING_DIM


def test_chunk_roundtrip_preserves_vector(db, version):
    chunk = DocumentChunk(
        document_version_id=version.id,
        chunk_index=0,
        content="Les examens sont obligatoires.",
        page_number=1,
        vecteur=_vector(0.25),
    )
    db.add(chunk)
    db.commit()

    loaded = db.get(DocumentChunk, chunk.id)
    assert loaded.content == "Les examens sont obligatoires."
    assert loaded.page_number == 1
    assert len(loaded.vecteur) == EMBEDDING_DIM
    assert loaded.vecteur == pytest.approx(_vector(0.25))
    assert loaded.version.version_number == 1


def test_duplicate_chunk_index_rejected(db, version):
    db.add(DocumentChunk(document_version_id=version.id, chunk_index=0, content="a", vecteur=_vector(0.1)))
    db.flush()
    db.add(DocumentChunk(document_version_id=version.id, chunk_index=0, content="b", vecteur=_vector(0.1)))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_deleting_version_cascades_to_chunks(db, version):
    chunk = DocumentChunk(
        document_version_id=version.id, chunk_index=0, content="a", vecteur=_vector(0.1)
    )
    db.add(chunk)
    db.commit()
    chunk_id = chunk.id
    db.delete(version)
    db.commit()
    assert db.get(DocumentChunk, chunk_id) is None
