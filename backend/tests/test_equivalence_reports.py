"""API tests for equivalence report persistence and human review decisions (SA-72)."""

from io import BytesIO
from uuid import uuid4

from docx import Document as DocxDocument
import pytest

from config.settings import settings
from models.catalog import Institution, Program, ProgramCourse
from models.equivalence import (
    EquivalenceCourse,
    EquivalenceDocument,
    EquivalenceDossier,
    EquivalenceReport,
)
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "document_storage_dir", str(tmp_path / "uploads"))

    inst_iit = Institution(code=f"IIT72{uuid4().hex[:3].upper()}", name_fr="IIT Test")
    inst_isb = Institution(code=f"ISB72{uuid4().hex[:3].upper()}", name_fr="ISB Test")
    db.add_all([inst_iit, inst_isb])
    db.flush()

    prog = Program(
        institution_id=inst_iit.id,
        code=f"ING-72-{uuid4().hex[:4].upper()}",
        name_fr="Cycle Ingénieur Informatique",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand72a-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Mehdi",
        last_name="Ayadi",
        institution_id=None,
    )
    cand_b = User(
        email=f"cand72b-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Ons",
        last_name="Ben Amor",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp72-iit-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst_iit.id,
    )
    resp_isb = User(
        email=f"resp72-isb-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Sonia",
        last_name="Triki",
        institution_id=inst_isb.id,
    )
    admin = User(
        email=f"admin72-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="ADMINISTRATEUR",
        first_name="Super",
        last_name="Admin",
        institution_id=None,
    )
    db.add_all([prog, cand_a, cand_b, resp_iit, resp_isb, admin])
    db.flush()

    db.add_all(
        [
            ProgramCourse(
                program_id=prog.id,
                code="ING-ALGO-1",
                title="Algorithmique avancée",
                semester="S1",
                credits=6.0,
                hours_total=42.0,
                competencies=["Graphes", "Complexité"],
                is_required=True,
            ),
            ProgramCourse(
                program_id=prog.id,
                code="ING-SEC-1",
                title="Sécurité des systèmes d'information",
                semester="S2",
                credits=4.0,
                hours_total=30.0,
                competencies=["Cryptographie", "Contrôle d'accès"],
                is_required=True,
            ),
        ]
    )
    db.commit()

    yield {
        "prog": prog,
        "cand_a": cand_a,
        "resp_iit": resp_iit,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_iit": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
        "headers_isb": {"Authorization": f"Bearer {create_access_token(resp_isb.id, resp_isb.role)}"},
        "headers_admin": {"Authorization": f"Bearer {create_access_token(admin.id, admin.role)}"},
    }

    cand_ids = [cand_a.id, cand_b.id]
    dossier_ids = [
        row.id
        for row in db.query(EquivalenceDossier.id)
        .filter(EquivalenceDossier.candidate_id.in_(cand_ids))
        .all()
    ]
    if dossier_ids:
        db.query(EquivalenceReport).filter(EquivalenceReport.dossier_id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
        db.query(EquivalenceCourse).filter(EquivalenceCourse.dossier_id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
        db.query(EquivalenceDocument).filter(EquivalenceDocument.dossier_id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
        db.query(EquivalenceDossier).filter(EquivalenceDossier.id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
    db.query(ProgramCourse).filter_by(program_id=prog.id).delete(synchronize_session=False)
    db.query(User).filter(
        User.id.in_([cand_a.id, cand_b.id, resp_iit.id, resp_isb.id, admin.id])
    ).delete(synchronize_session=False)
    db.query(Program).filter_by(id=prog.id).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_iit.id, inst_isb.id])).delete(
        synchronize_session=False
    )
    db.commit()


def _make_transcript_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Relevé de notes", level=1)
    table = doc.add_table(rows=2, cols=5)
    headers = ["Code", "Matière", "Crédits", "VH", "Note"]
    row = ["INF101", "Algorithmique avancée", "6", "42h", "16/20"]
    for i, h in enumerate(headers):
        table.rows[0].cells[i].text = h
    for i, v in enumerate(row):
        table.rows[1].cells[i].text = v
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _create_submitted_dossier(client, env):
    dossier_id = client.post(
        "/api/equivalences/dossiers",
        json={"target_program_id": env["prog"].id, "academic_year": "2026/2027"},
        headers=env["headers_a"],
    ).json()["id"]
    up = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/documents",
        headers=env["headers_a"],
        data={"document_kind": "TRANSCRIPT"},
        files={"file": ("releve.docx", _make_transcript_docx_bytes(), "application/octet-stream")},
    )
    assert up.status_code == 201, up.text
    sub = client.post(f"/api/equivalences/dossiers/{dossier_id}/submit", headers=env["headers_a"])
    assert sub.status_code == 200
    return dossier_id


def test_generate_and_read_report_transitions_to_to_review(client, env):
    dossier_id = _create_submitted_dossier(client, env)

    missing = client.get(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_a"])
    assert missing.status_code == 404

    generated = client.post(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_a"])
    assert generated.status_code == 200, generated.text
    report = generated.json()
    assert report["dossier_id"] == dossier_id
    assert report["status"] == "TO_REVIEW"
    assert report["status_label"] == "À examiner"
    assert report["missing_courses_count"] == 1
    assert report["missing_courses_snapshot"][0]["code"] == "ING-SEC-1"
    assert report["comparison_snapshot"]["target_program_id"] == env["prog"].id

    # Both candidate owner and owning institution Responsable can inspect the saved report.
    assert client.get(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_a"]).status_code == 200
    assert client.get(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_iit"]).status_code == 200

    # Other candidate and non-owning institution Responsable are denied.
    assert client.get(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_b"]).status_code == 403
    assert client.get(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_isb"]).status_code == 403

    # Dossier status reflects TO_REVIEW.
    detail = client.get(f"/api/equivalences/dossiers/{dossier_id}", headers=env["headers_a"]).json()
    assert detail["status"] == "TO_REVIEW"


def test_human_decision_approval_and_institution_scoping(client, env):
    # A DRAFT dossier is invisible to reviewers until submitted.
    draft_id = client.post(
        "/api/equivalences/dossiers",
        json={"target_program_id": env["prog"].id, "academic_year": "2026/2027"},
        headers=env["headers_a"],
    ).json()["id"]
    assert client.get("/api/equivalences/review/dossiers", headers=env["headers_iit"]).json() == []
    assert client.get(f"/api/equivalences/review/dossiers/{draft_id}", headers=env["headers_iit"]).status_code == 409

    dossier_id = _create_submitted_dossier(client, env)
    assert client.post(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_a"]).status_code == 200

    # IIT Responsable sees it in review queue; ISB Responsable does not.
    iit_queue = client.get("/api/equivalences/review/dossiers?status=TO_REVIEW", headers=env["headers_iit"]).json()
    assert [d["id"] for d in iit_queue] == [dossier_id]
    assert client.get("/api/equivalences/review/dossiers", headers=env["headers_isb"]).json() == []
    assert client.get(f"/api/equivalences/review/dossiers/{dossier_id}", headers=env["headers_iit"]).status_code == 200
    assert client.get(f"/api/equivalences/review/dossiers/{dossier_id}", headers=env["headers_isb"]).status_code == 403

    # Candidate cannot self-approve.
    assert (
        client.post(
            f"/api/equivalences/dossiers/{dossier_id}/decision",
            json={"decision": "APPROVED", "decision_comment": "Auto-validé"},
            headers=env["headers_a"],
        ).status_code
        == 403
    )

    # Other institution cannot approve.
    assert (
        client.post(
            f"/api/equivalences/dossiers/{dossier_id}/decision",
            json={"decision": "APPROVED"},
            headers=env["headers_isb"],
        ).status_code
        == 403
    )

    # Owning institution approves -> locks report and updates dossier to APPROVED.
    approved = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/decision",
        json={"decision": "APPROVED", "decision_comment": "Équivalence S1 validée sous réserve de ING-SEC-1."},
        headers=env["headers_iit"],
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "APPROVED"
    assert body["status_label"] == "Validé"
    assert body["reviewer_id"] == str(env["resp_iit"].id)
    assert body["reviewer_name"] == "Karim Trabelsi"
    assert body["decided_at"] is not None

    dossier_after = client.get(f"/api/equivalences/dossiers/{dossier_id}", headers=env["headers_a"]).json()
    assert dossier_after["status"] == "APPROVED"

    # Once finalized, neither re-decision nor report regeneration is allowed.
    assert (
        client.post(
            f"/api/equivalences/dossiers/{dossier_id}/decision",
            json={"decision": "REJECTED", "decision_comment": "Changement tardif"},
            headers=env["headers_iit"],
        ).status_code
        == 409
    )
    assert (
        client.post(f"/api/equivalences/dossiers/{dossier_id}/report", headers=env["headers_iit"]).status_code
        == 409
    )


def test_rejection_requires_comment_and_persists_report_even_from_submitted(client, env):
    dossier_id = _create_submitted_dossier(client, env)

    no_comment = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/decision",
        json={"decision": "REJECTED"},
        headers=env["headers_iit"],
    )
    assert no_comment.status_code == 422

    rejected = client.post(
        f"/api/equivalences/dossiers/{dossier_id}/decision",
        json={"decision": "REJECTED", "decision_comment": "Trop de matières obligatoires manquantes."},
        headers=env["headers_iit"],
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "REJECTED"
    assert rejected.json()["status_label"] == "Refusé"
    assert rejected.json()["decision_comment"] == "Trop de matières obligatoires manquantes."

    # Admin can view across institutions.
    admin_list = client.get("/api/equivalences/review/dossiers?status=REJECTED", headers=env["headers_admin"]).json()
    assert any(d["id"] == dossier_id for d in admin_list)
