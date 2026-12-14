"""Tests for the synchronization worker (SA-47)."""

from uuid import uuid4

import fitz
import pytest

from models.catalog import Institution
from models.document import EMBEDDING_DIM, Document, DocumentChunk, DocumentVersion, SyncJob
from services.embedding_service import MockEmbeddingProvider
from services.sync_worker import process_pending_jobs

PAGE_TEXT = "Article 1. Les frais de scolarité de la licence informatique sont fixés à 3500 TND.\n" + (
    "Les étudiants doivent respecter le calendrier officiel des examens. " * 20
)


@pytest.fixture
def storage(tmp_path, monkeypatch):
    from config.settings import settings

    target = tmp_path / "uploads"
    monkeypatch.setattr(settings, "document_storage_dir", str(target))
    target.mkdir(parents=True)
    return target


@pytest.fixture
def environment(db, storage):
    inst = Institution(code=f"T{uuid4().hex[:6].upper()}", name_fr="Institution de test")
    db.add(inst)
    db.flush()
    pdf = storage / f"{uuid4().hex}.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), PAGE_TEXT)
    doc.save(str(pdf))
    doc.close()
    document = Document(title="Règlement financier", institution_id=inst.id, source_type="TARIFS")
    version = DocumentVersion(document=document, file_path=pdf.name, version_number=1, is_active=True)
    db.add_all([document, version])
    db.flush()
    yield inst, document, version
    db.query(SyncJob).filter_by(document_id=document.id).delete(synchronize_session=False)
    db.query(DocumentChunk).filter_by(document_version_id=version.id).delete(synchronize_session=False)
    db.query(DocumentVersion).filter_by(id=version.id).delete(synchronize_session=False)
    db.query(Document).filter_by(id=document.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def test_process_pending_job_indexes_chunks(db, environment):
    _, document, version = environment
    db.add(SyncJob(document_id=document.id, document_version_id=version.id, operation="add"))
    db.commit()

    report = process_pending_jobs(db, provider=MockEmbeddingProvider())
    assert (report.processed, report.succeeded, report.failed) == (1, 1, 0)

    chunks = db.query(DocumentChunk).filter_by(document_version_id=version.id).order_by(DocumentChunk.chunk_index).all()
    assert chunks
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(len(chunk.vecteur) == EMBEDDING_DIM for chunk in chunks)
    assert "frais de scolarité" in chunks[0].content

    job = db.query(SyncJob).first()
    assert job.status == "succeeded"
    assert job.started_at is not None and job.completed_at is not None


def test_missing_file_fails_job(db, environment, storage):
    _, document, version = environment
    version.file_path = "absent.pdf"
    db.add(SyncJob(document_id=document.id, document_version_id=version.id, operation="add"))
    db.commit()

    report = process_pending_jobs(db, provider=MockEmbeddingProvider(), storage_root=storage)
    assert (report.processed, report.failed) == (1, 1)
    job = db.query(SyncJob).first()
    assert job.status == "failed"
    assert job.error_message
    assert report.errors[0]["job_id"] == job.id


def test_update_operation_replaces_chunks_without_duplicates(db, environment, storage):
    _, document, version = environment
    db.add(SyncJob(document_id=document.id, document_version_id=version.id, operation="add"))
    db.commit()
    process_pending_jobs(db, provider=MockEmbeddingProvider(), storage_root=storage)
    first_count = db.query(DocumentChunk).filter_by(document_version_id=version.id).count()
    assert first_count > 0

    pdf = storage / version.file_path
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Nouvelle version: les frais passent à 4000 TND pour 2027.")
    doc.save(str(pdf))
    doc.close()

    db.add(SyncJob(document_id=document.id, document_version_id=version.id, operation="update"))
    db.commit()
    report = process_pending_jobs(db, provider=MockEmbeddingProvider(), storage_root=storage)
    assert report.succeeded == 1
    chunks = db.query(DocumentChunk).filter_by(document_version_id=version.id).all()
    content = " ".join(chunk.content for chunk in chunks)
    assert len(chunks) == 1
    assert "4000 TND" in content
    assert "3500" not in content


def test_run_sync_jobs_endpoint(client, db, environment, storage):
    from models.user import User
    from services.auth_service import create_access_token, hash_password

    _, document, version = environment
    assert client.post("/api/documents/sync-jobs/run").status_code == 401

    home = Institution(code=f"H{uuid4().hex[:6].upper()}", name_fr="Institution du responsable")
    user = User(
        email=f"resp-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Res",
        last_name="Ponsable",
        institution_id=None,
    )
    db.add(home)
    db.flush()
    user.institution_id = home.id
    db.add(user)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}

    db.add(SyncJob(document_id=document.id, document_version_id=version.id, operation="add"))
    db.commit()
    response = client.post("/api/documents/sync-jobs/run", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert (body["processed"], body["succeeded"], body["failed"]) == (1, 1, 0)

    db.query(SyncJob).filter_by(document_id=document.id).delete(synchronize_session=False)
    db.query(User).filter_by(id=user.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=home.id).delete(synchronize_session=False)
    db.commit()
