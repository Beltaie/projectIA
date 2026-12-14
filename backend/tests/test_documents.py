"""Tests for the document pipeline models (SA-39) and their Pydantic schemas."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from models.catalog import Institution
from models.document import Document, DocumentVersion, SyncJob
from schemas.document import DocumentCreate, DocumentOut


@pytest.fixture
def institution(db):
    inst = Institution(code=f"T{uuid4().hex[:6].upper()}", name_fr="Institution de test")
    db.add(inst)
    db.flush()
    yield inst
    doc_ids = [row.id for row in db.query(Document.id).filter_by(institution_id=inst.id).all()]
    if doc_ids:
        db.query(SyncJob).filter(SyncJob.document_id.in_(doc_ids)).delete(synchronize_session=False)
        db.query(DocumentVersion).filter(DocumentVersion.document_id.in_(doc_ids)).delete(
            synchronize_session=False
        )
        db.query(Document).filter(Document.id.in_(doc_ids)).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def _make_document(db, institution, title="Règlement des examens"):
    doc = Document(title=title, institution_id=institution.id, source_type="REGLEMENT")
    db.add(doc)
    db.flush()
    return doc


def test_document_with_versions(db, institution):
    doc = _make_document(db, institution)
    v1 = DocumentVersion(document_id=doc.id, file_path="uploads/reglement_v1.pdf", version_number=1)
    v2 = DocumentVersion(document_id=doc.id, file_path="uploads/reglement_v2.pdf", version_number=2, is_active=True)
    db.add_all([v1, v2])
    db.commit()

    db.refresh(doc)
    assert [v.version_number for v in doc.versions] == [1, 2]
    assert [v.is_active for v in doc.versions] == [False, True]
    assert doc.versions[1].file_path == "uploads/reglement_v2.pdf"


def test_duplicate_version_number_rejected(db, institution):
    doc = _make_document(db, institution)
    db.add(DocumentVersion(document_id=doc.id, file_path="a.pdf", version_number=1))
    db.flush()
    db.add(DocumentVersion(document_id=doc.id, file_path="b.pdf", version_number=1))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_sync_job_lifecycle(db, institution):
    doc = _make_document(db, institution)
    version = DocumentVersion(document_id=doc.id, file_path="a.pdf", version_number=1, is_active=True)
    db.add(version)
    db.flush()

    job = SyncJob(document_id=doc.id, document_version_id=version.id, operation="add")
    db.add(job)
    db.commit()
    assert job.status == "pending"
    assert job.started_at is None

    job.status = "running"
    job.started_at = datetime.now(timezone.utc)
    db.flush()
    job.status = "succeeded"
    job.completed_at = datetime.now(timezone.utc)
    db.commit()

    db.refresh(job)
    assert job.status == "succeeded"
    assert job.started_at is not None and job.completed_at is not None
    assert job.version.version_number == 1


def test_sync_job_invalid_status_rejected(db, institution):
    doc = _make_document(db, institution)
    db.add(SyncJob(document_id=doc.id, operation="add", status="nope"))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_sync_job_invalid_operation_rejected(db, institution):
    doc = _make_document(db, institution)
    db.add(SyncJob(document_id=doc.id, operation="replace"))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_document_create_schema_validation():
    payload = {"title": "Brochure IIT", "institution_id": 1, "source_type": "BROCHURE"}
    assert DocumentCreate(**payload).source_type == "BROCHURE"

    with pytest.raises(ValidationError):
        DocumentCreate(**{**payload, "title": ""})
    with pytest.raises(ValidationError):
        DocumentCreate(**{**payload, "source_type": "PDF"})
    with pytest.raises(ValidationError):
        DocumentCreate(**{**payload, "institution_id": 0})


def test_document_out_serialization(db, institution):
    doc = _make_document(db, institution, title="Calendrier 2026-2027")
    db.add(DocumentVersion(document_id=doc.id, file_path="c.pdf", version_number=1, is_active=True))
    db.commit()
    db.refresh(doc)

    out = DocumentOut.model_validate(doc)
    assert out.title == "Calendrier 2026-2027"
    assert out.source_type == "REGLEMENT"
    assert len(out.versions) == 1
    assert out.versions[0].is_active is True
