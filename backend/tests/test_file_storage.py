"""Tests for the shared upload validation and isolated file storage service (SA-42 / SA-70)."""

import asyncio
from io import BytesIO
from uuid import uuid4

import pytest
from starlette.datastructures import UploadFile

from config.settings import settings
from core.errors import AppError
from models.catalog import Institution
from models.user import User
from services.auth_service import create_access_token, hash_password
from services.file_storage import (
    delete_stored_file,
    resolve_stored_path,
    save_upload_file,
)


def _upload(filename: str, data: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=BytesIO(data))


def test_save_upload_file_isolated_subdir_resolve_and_delete(tmp_path):
    stored = asyncio.run(
        save_upload_file(
            _upload("C:\\Users\\demo\\releve_S1.pdf", b"%PDF-1.4\ncontent"),
            base_dir=tmp_path,
            subdir="equivalences/cand-42",
            verify_signature=True,
        )
    )
    assert stored.original_filename == "releve_S1.pdf"
    assert stored.extension == ".pdf"
    assert stored.relative_path.startswith("equivalences/cand-42/")
    assert stored.size_bytes == len(b"%PDF-1.4\ncontent")
    assert len(stored.sha256) == 64
    assert stored.storage_path.exists()

    resolved = resolve_stored_path(stored.relative_path, base_dir=tmp_path)
    assert resolved == stored.storage_path.resolve()

    assert delete_stored_file(stored.relative_path, base_dir=tmp_path) is True
    assert not stored.storage_path.exists()
    assert delete_stored_file(stored.relative_path, base_dir=tmp_path) is False


def test_save_upload_file_validation_and_traversal_guards(tmp_path):
    with pytest.raises(AppError) as exc_empty:
        asyncio.run(save_upload_file(_upload("vide.pdf", b""), base_dir=tmp_path))
    assert exc_empty.value.status_code == 400
    assert exc_empty.value.code == "empty_file"

    with pytest.raises(AppError) as exc_size:
        asyncio.run(
            save_upload_file(_upload("grand.pdf", b"%PDF-1.4 payload"), base_dir=tmp_path, max_bytes=5)
        )
    assert exc_size.value.status_code == 413
    assert exc_size.value.code == "file_too_large"

    with pytest.raises(AppError) as exc_ext:
        asyncio.run(save_upload_file(_upload("notes.txt", b"hello"), base_dir=tmp_path))
    assert exc_ext.value.status_code == 400
    assert exc_ext.value.code == "unsupported_file_type"

    with pytest.raises(AppError) as exc_sig_pdf:
        asyncio.run(
            save_upload_file(
                _upload("faux.pdf", b"not a real pdf"),
                base_dir=tmp_path,
                verify_signature=True,
            )
        )
    assert exc_sig_pdf.value.code == "invalid_file_signature"

    with pytest.raises(AppError) as exc_sig_docx:
        asyncio.run(
            save_upload_file(
                _upload("faux.docx", b"not a zip archive"),
                base_dir=tmp_path,
                verify_signature=True,
            )
        )
    assert exc_sig_docx.value.code == "invalid_file_signature"

    valid_docx = asyncio.run(
        save_upload_file(
            _upload("descriptif.docx", b"PK\x03\x04fakezip"),
            base_dir=tmp_path,
            verify_signature=True,
        )
    )
    assert valid_docx.storage_path.exists()

    with pytest.raises(AppError) as exc_subdir:
        asyncio.run(
            save_upload_file(_upload("ok.pdf", b"%PDF-1.4"), base_dir=tmp_path, subdir="../outside")
        )
    assert exc_subdir.value.code == "invalid_storage_subdir"

    with pytest.raises(AppError) as exc_path:
        resolve_stored_path("../secret.pdf", base_dir=tmp_path)
    assert exc_path.value.code == "invalid_file_path"


def test_documents_upload_rejects_empty_and_missing_institution_cleanly(client, db, tmp_path, monkeypatch):
    storage = tmp_path / "uploads"
    monkeypatch.setattr(settings, "document_storage_dir", str(storage))

    inst = Institution(code=f"S{uuid4().hex[:6].upper()}", name_fr="Inst Stockage")
    db.add(inst)
    db.flush()
    user = User(
        email=f"resp-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Resp",
        last_name="Stockage",
        institution_id=inst.id,
    )
    db.add(user)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}

    try:
        res_empty = client.post(
            "/api/documents/upload",
            headers=headers,
            data={"title": "Fichier vide", "institution_id": inst.id, "source_type": "REGLEMENT"},
            files={"file": ("vide.pdf", b"", "application/pdf")},
        )
        assert res_empty.status_code == 400
        assert res_empty.json()["error"]["code"] == "empty_file"

        res_missing_inst = client.post(
            "/api/documents/upload",
            headers=headers,
            data={"title": "Inst absente", "institution_id": 999999, "source_type": "REGLEMENT"},
            files={"file": ("ok.pdf", b"%PDF-1.4 test", "application/pdf")},
        )
        assert res_missing_inst.status_code == 404
        assert res_missing_inst.json()["error"]["code"] == "institution_not_found"
        assert not storage.exists() or list(storage.iterdir()) == []
    finally:
        db.query(User).filter_by(id=user.id).delete(synchronize_session=False)
        db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
        db.commit()
