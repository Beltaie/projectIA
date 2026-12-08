"""Tests for the document upload/listing API (SA-40)."""

from uuid import uuid4

import pytest

from config.settings import settings
from models.catalog import Institution
from models.document import Document
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def storage(tmp_path, monkeypatch):
    target = tmp_path / "uploads"
    monkeypatch.setattr(settings, "document_storage_dir", str(target))
    return target


@pytest.fixture
def institution(db):
    inst = Institution(code=f"T{uuid4().hex[:6].upper()}", name_fr="Institution de test")
    db.add(inst)
    # Commit (not flush): on PostgreSQL the app uses a separate connection and
    # would not see an uncommitted row.
    db.commit()
    yield inst
    db.query(Document).filter_by(institution_id=inst.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def _headers_fixture(role):
    @pytest.fixture
    def _headers(db):
        institution_id = None
        if role == "RESPONSABLE":
            home = Institution(code=f"H{uuid4().hex[:6].upper()}", name_fr="Institution du responsable")
            db.add(home)
            db.flush()
            institution_id = home.id
        user = User(
            email=f"{role.lower()}-{uuid4().hex[:6]}@test.tn",
            password_hash=hash_password("secret123"),
            role=role,
            first_name="Test",
            last_name="User",
            institution_id=institution_id,
        )
        db.add(user)
        db.commit()
        yield {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}
        db.query(User).filter_by(id=user.id).delete(synchronize_session=False)
        if institution_id is not None:
            db.query(Institution).filter_by(id=institution_id).delete(synchronize_session=False)
        db.commit()

    return _headers


manager_headers = _headers_fixture("RESPONSABLE")
candidate_headers = _headers_fixture("CANDIDAT")


def _upload(client, headers, institution, name="reglement.pdf", payload=None, content=b"%PDF-1.4 fake"):
    data = {"title": "Règlement des examens", "institution_id": institution.id, "source_type": "REGLEMENT"}
    if payload:
        data.update(payload)
    return client.post(
        "/api/documents/upload",
        headers=headers,
        data=data,
        files={"file": (name, content, "application/octet-stream")},
    )


def test_upload_creates_document_version_and_sync_job(client, manager_headers, institution, storage):
    res = _upload(client, manager_headers, institution)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["title"] == "Règlement des examens"
    assert len(body["versions"]) == 1
    assert body["versions"][0]["is_active"] is True
    assert body["versions"][0]["version_number"] == 1
    assert (storage / body["versions"][0]["file_path"]).exists()

    detail = client.get(f"/api/documents/{body['id']}", headers=manager_headers)
    assert detail.status_code == 200
    jobs = detail.json()["sync_jobs"]
    assert len(jobs) == 1
    assert jobs[0]["operation"] == "add"
    assert jobs[0]["status"] == "pending"


def test_upload_rejects_unsupported_extension(client, manager_headers, institution):
    res = _upload(client, manager_headers, institution, name="notes.txt")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "unsupported_file_type"


def test_upload_rejects_invalid_source_type(client, manager_headers, institution):
    res = _upload(client, manager_headers, institution, payload={"source_type": "PDF"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_source_type"


def test_upload_rejects_unknown_institution(client, manager_headers, institution):
    res = _upload(client, manager_headers, institution, payload={"institution_id": 999999})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "institution_not_found"


def test_upload_requires_authentication(client, institution):
    res = _upload(client, {}, institution)
    assert res.status_code == 401


def test_upload_forbidden_for_candidate(client, candidate_headers, institution):
    res = _upload(client, candidate_headers, institution)
    assert res.status_code == 403


def test_list_documents_with_filters(client, manager_headers, institution):
    assert _upload(client, manager_headers, institution).status_code == 201
    assert (
        _upload(
            client,
            manager_headers,
            institution,
            name="brochure.docx",
            payload={"title": "Brochure IIT", "source_type": "BROCHURE"},
        ).status_code
        == 201
    )

    all_docs = client.get("/api/documents", headers=manager_headers)
    assert all_docs.status_code == 200
    assert len(all_docs.json()) == 2

    filtered = client.get("/api/documents?source_type=BROCHURE", headers=manager_headers)
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["title"] == "Brochure IIT"

    by_institution = client.get(f"/api/documents?institution_id={institution.id}", headers=manager_headers)
    assert len(by_institution.json()) == 2


def test_get_unknown_document_returns_404(client, manager_headers):
    res = client.get("/api/documents/424242", headers=manager_headers)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "document_not_found"
