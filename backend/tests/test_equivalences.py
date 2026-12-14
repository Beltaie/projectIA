"""API and service tests for candidate equivalence dossiers (SA-70)."""

from io import BytesIO
from uuid import uuid4

from docx import Document as DocxDocument
import fitz
import pytest

from config.settings import settings
from models.catalog import Institution, Program
from models.document import Document
from models.equivalence import EquivalenceCourse, EquivalenceDocument, EquivalenceDossier
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def storage(tmp_path, monkeypatch):
    target = tmp_path / "uploads"
    monkeypatch.setattr(settings, "document_storage_dir", str(target))
    return target


@pytest.fixture
def env(db, storage):
    inst = Institution(code=f"EQ{uuid4().hex[:5].upper()}", name_fr="IIT Test")
    db.add(inst)
    db.flush()

    program = Program(
        institution_id=inst.id,
        code=f"ING-GL-{uuid4().hex[:5].upper()}",
        name_fr="Cycle Ingénieur Génie Logiciel",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand-a-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Amine",
        last_name="Ben Ali",
        institution_id=None,
    )
    cand_b = User(
        email=f"cand-b-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Sarra",
        last_name="Kacem",
        institution_id=None,
    )
    resp = User(
        email=f"resp-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst.id,
    )
    db.add_all([program, cand_a, cand_b, resp])
    db.commit()

    yield {
        "inst": inst,
        "program": program,
        "cand_a": cand_a,
        "cand_b": cand_b,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_resp": {"Authorization": f"Bearer {create_access_token(resp.id, resp.role)}"},
        "storage": storage,
    }

    cand_ids = [cand_a.id, cand_b.id]
    dossier_ids = [
        row.id
        for row in db.query(EquivalenceDossier.id)
        .filter(EquivalenceDossier.candidate_id.in_(cand_ids))
        .all()
    ]
    if dossier_ids:
        db.query(EquivalenceCourse).filter(EquivalenceCourse.dossier_id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
        db.query(EquivalenceDocument).filter(EquivalenceDocument.dossier_id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
        db.query(EquivalenceDossier).filter(EquivalenceDossier.id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
    db.query(User).filter(User.id.in_([cand_a.id, cand_b.id, resp.id])).delete(
        synchronize_session=False
    )
    db.query(Program).filter_by(id=program.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def _make_transcript_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Relevé de notes officiel", level=1)
    doc.add_paragraph("Établissement : ISET Sfax")
    doc.add_paragraph("Diplôme : Licence en Informatique")
    doc.add_paragraph("Année universitaire : 2024/2025")
    table = doc.add_table(rows=4, cols=6)
    headers = ["Code", "Matière", "Semestre", "Crédits", "VH", "Note"]
    rows = [
        ["INF101", "Algorithmique avancée", "S1", "6", "42h", "15.5/20"],
        ["MAT102", "Algèbre linéaire", "S1", "4", "30h", "14/20"],
        ["", "Moyenne générale", "", "", "", "14.9/20"],
    ]
    for col, label in enumerate(headers):
        table.rows[0].cells[col].text = label
    for r_idx, row_vals in enumerate(rows, start=1):
        for c_idx, val in enumerate(row_vals):
            table.rows[r_idx].cells[c_idx].text = val
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_course_description_pdf_bytes() -> bytes:
    pdf = fitz.open()
    page = pdf.new_page()
    lines = [
        ("Descriptif de matière : INF201 - Systèmes d'exploitation", 16),
        ("Semestre 2", 12),
        ("Crédits : 5 ECTS | CM : 21h | TD : 14h", 10),
        ("Compétences : Gestion mémoire; Ordonnancement; Concurrence", 10),
        ("Contenu : Processus, threads, synchronisation, systèmes de fichiers.", 10),
    ]
    y = 60
    for text, size in lines:
        page.insert_text((72, y), text, fontsize=size)
        y += 26
    data = pdf.tobytes()
    pdf.close()
    return data


def _make_blank_image_pixmap():
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 16, 16), False)
    pix.clear_with(255)
    return pix


def test_equivalence_requires_candidate_auth_and_strict_ownership(client, env):
    payload = {"target_program_id": env["program"].id, "academic_year": "2026/2027"}

    assert client.post("/api/equivalences/dossiers", json=payload).status_code == 401
    res_resp = client.post("/api/equivalences/dossiers", json=payload, headers=env["headers_resp"])
    assert res_resp.status_code == 403

    created = client.post("/api/equivalences/dossiers", json=payload, headers=env["headers_a"])
    assert created.status_code == 201, created.text
    dossier = created.json()
    assert dossier["status"] == "DRAFT"
    assert dossier["dossier_number"].startswith("EQ-")

    # Candidate B cannot view, modify, upload to, or submit Candidate A's dossier.
    did = dossier["id"]
    assert client.get("/api/equivalences/dossiers", headers=env["headers_b"]).json() == []
    assert client.get(f"/api/equivalences/dossiers/{did}", headers=env["headers_b"]).status_code == 403
    assert (
        client.patch(
            f"/api/equivalences/dossiers/{did}",
            json={"previous_diploma": "Hack"},
            headers=env["headers_b"],
        ).status_code
        == 403
    )
    assert client.post(f"/api/equivalences/dossiers/{did}/submit", headers=env["headers_b"]).status_code == 403


def test_upload_transcript_docx_extracts_courses_and_metadata_without_leaking_to_rag(client, db, env):
    res = client.post(
        "/api/equivalences/dossiers",
        json={"target_program_id": env["program"].id, "academic_year": "2026/2027"},
        headers=env["headers_a"],
    )
    assert res.status_code == 201
    dossier_id = res.json()["id"]

    upload = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={
            "file": (
                "releve_S1.docx",
                _make_transcript_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert upload.status_code == 201, upload.text
    body = upload.json()
    assert body["document"]["extraction_status"] == "complete"
    assert body["document"]["file_path"].startswith(f"equivalences/dossier-{dossier_id}/")
    assert body["dossier_metadata_updated"] is True

    courses = body["extracted_courses"]
    assert len(courses) == 2
    assert courses[0]["code"] == "INF101"
    assert courses[0]["title"] == "Algorithmique avancée"
    assert courses[0]["credits"] == 6.0
    assert courses[0]["hours_total"] == 42.0
    assert courses[0]["grade"] == 15.5
    assert courses[0]["is_verified_by_candidate"] is False

    # Check dossier auto-fill and isolation from RAG documents table.
    detail = client.get(f"/api/equivalences/dossiers/{dossier_id}", headers=env["headers_a"]).json()
    assert detail["previous_institution"] == "ISET Sfax"
    assert detail["previous_diploma"] == "Licence en Informatique"
    assert db.query(Document).filter_by(title="releve_S1.docx").count() == 0


def test_upload_course_description_pdf_and_handle_scanned_or_invalid_files(client, env):
    dossier_id = client.post(
        "/api/equivalences/dossiers",
        json={"target_program_id": env["program"].id, "academic_year": "2026/2027"},
        headers=env["headers_a"],
    ).json()["id"]

    # 1. Valid course description PDF
    desc_res = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "COURSE_DESCRIPTION"},
        files={"file": ("descriptif_os.pdf", _make_course_description_pdf_bytes(), "application/pdf")},
    )
    assert desc_res.status_code == 201, desc_res.text
    desc_courses = desc_res.json()["extracted_courses"]
    assert desc_courses
    assert desc_courses[0]["code"] == "INF201"
    assert desc_courses[0]["credits"] == 5.0
    assert desc_courses[0]["hours_total"] == 35.0
    assert "Gestion mémoire" in desc_courses[0]["competencies"]

    # 2. Invalid signature rejected with 400
    bad_sig = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
    )
    assert bad_sig.status_code == 400
    assert bad_sig.json()["error"]["code"] == "invalid_file_signature"

    # 3. Encrypted PDF rejected with 422
    locked = fitz.open()
    locked.new_page().insert_text((72, 72), "Secret")
    locked_bytes = locked.tobytes(
        encryption=fitz.PDF_ENCRYPT_AES_256,
        user_pw="secret",
        owner_pw="owner",
    )
    locked.close()
    res_locked = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={"file": ("locked.pdf", locked_bytes, "application/pdf")},
    )
    assert res_locked.status_code == 422
    assert res_locked.json()["error"]["code"] == "encrypted_pdf"

    # 4. Pure scanned PDF accepted as failed-extraction attachment with explicit warning
    scanned = fitz.open()
    scanned.new_page().insert_image(fitz.Rect(40, 40, 200, 200), pixmap=_make_blank_image_pixmap())
    scanned_bytes = scanned.tobytes()
    scanned.close()
    res_scan = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={"file": ("scan.pdf", scanned_bytes, "application/pdf")},
    )
    assert res_scan.status_code == 201, res_scan.text
    assert res_scan.json()["document"]["extraction_status"] == "failed"
    assert res_scan.json()["document"]["extraction_warnings"]
    assert res_scan.json()["extracted_courses"] == []


def test_candidate_correction_workflow_and_submit_lock(client, env):
    dossier_id = client.post(
        "/api/equivalences/dossiers",
        json={"target_program_id": env["program"].id, "academic_year": "2026/2027"},
        headers=env["headers_a"],
    ).json()["id"]

    # Submitting an empty dossier must fail.
    empty_submit = client.post(f"/api/equivalences/dossiers/{dossier_id}/submit", headers=env["headers_a"])
    assert empty_submit.status_code == 400
    assert empty_submit.json()["error"]["code"] == "missing_equivalence_documents"

    upload = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={
            "file": (
                "releve.docx",
                _make_transcript_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    ).json()
    doc_id = upload["document"]["id"]
    first_course_id = upload["extracted_courses"][0]["id"]
    second_course_id = upload["extracted_courses"][1]["id"]

    # Correct an extracted course -> sets is_verified_by_candidate=True.
    patched = client.patch(
        f"/api/equivalences/dossiers/{dossier_id}/courses/{first_course_id}",
        headers=env["headers_a"],
        json={"title": "Algorithmique et Structures de Données", "credits": 7.0, "grade": 16.0},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["title"] == "Algorithmique et Structures de Données"
    assert patched.json()["credits"] == 7.0
    assert patched.json()["is_verified_by_candidate"] is True

    # Delete unwanted extracted course, then add a manual course.
    del_res = client.delete(
        f"/api/equivalences/dossiers/{dossier_id}/courses/{second_course_id}",
        headers=env["headers_a"],
    )
    assert del_res.status_code == 200
    assert del_res.json()["deleted_course_id"] == second_course_id

    added = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/courses",
        headers=env["headers_a"],
        json={
            "code": "RES204",
            "title": "Réseaux informatiques",
            "semester": "S2",
            "credits": 5.0,
            "hours_total": 36.0,
            "competencies": ["TCP/IP", "Routage"],
        },
    )
    assert added.status_code == 201, added.text
    added_id = added.json()["id"]

    # Bulk update/verify courses.
    bulk = client.put(
        f"/api/equivalences/dossiers/{dossier_id}/courses",
        headers=env["headers_a"],
        json={
            "courses": [
                {"id": added_id, "hours_total": 40.0, "is_verified_by_candidate": True},
            ]
        },
    )
    assert bulk.status_code == 200
    assert any(c["id"] == added_id and c["hours_total"] == 40.0 for c in bulk.json())

    # Update dossier metadata, then submit.
    upd = client.patch(
        f"/api/equivalences/dossiers/{dossier_id}",
        headers=env["headers_a"],
        json={"previous_institution": "ISET Sfax (Corrigé)", "candidate_comment": "Dossier complet."},
    )
    assert upd.status_code == 200
    assert upd.json()["previous_institution"] == "ISET Sfax (Corrigé)"

    submitted = client.post(f"/api/equivalences/dossiers/{dossier_id}/submit", headers=env["headers_a"])
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "SUBMITTED"
    assert submitted.json()["submitted_at"] is not None

    # Submitted dossier becomes read-only (409 locked).
    locked_patch = client.patch(
        f"/api/equivalences/dossiers/{dossier_id}/courses/{first_course_id}",
        headers=env["headers_a"],
        json={"credits": 8.0},
    )
    assert locked_patch.status_code == 409
    assert locked_patch.json()["error"]["code"] == "equivalence_dossier_locked"

    # Also verify document deletion removes physical file (on a second draft dossier).
    draft_id = client.post(
        "/api/equivalences/dossiers",
        json={"target_program_id": env["program"].id, "academic_year": "2026/2027"},
        headers=env["headers_a"],
    ).json()["id"]
    up2 = client.post(
        f"/api/equivalences/dossiers/{draft_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={"file": ("r2.docx", _make_transcript_docx_bytes(), "application/octet-stream")},
    ).json()
    stored_file = env["storage"] / up2["document"]["file_path"]
    assert stored_file.exists()
    del_doc = client.delete(
        f"/api/equivalences/dossiers/{draft_id}/documents/{up2['document']['id']}",
        headers=env["headers_a"],
    )
    assert del_doc.status_code == 200
    assert del_doc.json()["deleted_courses_count"] == 2
    assert not stored_file.exists()
    assert doc_id != up2["document"]["id"]
