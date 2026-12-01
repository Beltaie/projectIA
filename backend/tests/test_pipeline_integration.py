"""End-to-end pipeline test (SA-39/SA-43/SA-47/SA-51):
upload -> sync worker -> vectorised chunks -> hybrid search with citations."""

from uuid import uuid4

import fitz
import pytest

from config.settings import settings
from models.catalog import Institution
from models.document import Document
from models.user import User
from services.auth_service import create_access_token, hash_password

PAGE_TEXT = (
    "Le montant des frais d'inscription au cycle ingénieur GLID est de 6000 TND par an.\n\n"
    "Les candidats doivent déposer leur dossier avant le 30 juin 2027."
)


@pytest.fixture
def storage(tmp_path, monkeypatch):
    target = tmp_path / "uploads"
    monkeypatch.setattr(settings, "document_storage_dir", str(target))
    target.mkdir(parents=True)
    return target


@pytest.fixture
def manager_headers(db):
    home = Institution(code=f"H{uuid4().hex[:5].upper()}", name_fr="Institution du responsable")
    user = User(
        email=f"resp-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Res",
        last_name="Ponsable",
    )
    db.add(home)
    db.flush()
    user.institution_id = home.id
    db.add(user)
    db.commit()
    yield {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}
    db.query(User).filter_by(id=user.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=home.id).delete(synchronize_session=False)
    db.query(Document).delete(synchronize_session=False)
    db.commit()


@pytest.fixture
def institution(db):
    inst = Institution(code=f"T{uuid4().hex[:5].upper()}", name_fr="Institution cible")
    db.add(inst)
    # Commit (not flush): on PostgreSQL the app uses a separate connection and
    # would not see an uncommitted row.
    db.commit()
    yield inst
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def test_full_pipeline_upload_sync_search(client, db, manager_headers, institution, storage):
    pdf = storage / "source.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), PAGE_TEXT)
    doc.save(str(pdf))
    doc.close()

    upload = client.post(
        "/api/documents/upload",
        headers=manager_headers,
        data={"title": "Tarifs cycle ingénieur", "institution_id": institution.id, "source_type": "TARIFS"},
        files={"file": ("tarifs.pdf", pdf.read_bytes(), "application/pdf")},
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]

    before = client.post("/api/rag/search", json={"query": "frais d'inscription cycle ingénieur"})
    assert before.status_code == 200
    assert before.json()["results"] == []

    run = client.post("/api/documents/sync-jobs/run", headers=manager_headers)
    assert run.status_code == 200
    assert run.json()["succeeded"] == 1

    search = client.post("/api/rag/search", json={"query": "frais d'inscription cycle ingénieur"})
    assert search.status_code == 200
    results = search.json()["results"]
    assert results, "le chunk indexé doit être retrouvé"
    top = results[0]
    assert top["document_id"] == document_id
    assert top["document_title"] == "Tarifs cycle ingénieur"
    assert top["institution_code"] == institution.code
    assert top["page_number"] == 1
    assert "6000 TND" in top["content"]
