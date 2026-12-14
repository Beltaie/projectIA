"""Tests for official program curriculum courses (prérequis SA-71)."""

from uuid import uuid4

import fitz
import pytest

from config.settings import settings
from models.catalog import Institution, Program, ProgramCourse
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "document_storage_dir", str(tmp_path / "uploads"))

    inst_a = Institution(code=f"IA{uuid4().hex[:5].upper()}", name_fr="IIT Test")
    inst_b = Institution(code=f"IB{uuid4().hex[:5].upper()}", name_fr="ISB Test")
    db.add_all([inst_a, inst_b])
    db.flush()

    prog = Program(
        institution_id=inst_a.id,
        code=f"ING-INFO-{uuid4().hex[:4].upper()}",
        name_fr="Cycle Ingénieur Informatique",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    resp_a = User(
        email=f"resp-a-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Resp",
        last_name="IIT",
        institution_id=inst_a.id,
    )
    resp_b = User(
        email=f"resp-b-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Resp",
        last_name="ISB",
        institution_id=inst_b.id,
    )
    cand = User(
        email=f"cand-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Ali",
        last_name="Ben",
        institution_id=None,
    )
    db.add_all([prog, resp_a, resp_b, cand])
    db.commit()

    yield {
        "prog": prog,
        "resp_a": resp_a,
        "resp_b": resp_b,
        "cand": cand,
        "headers_a": {"Authorization": f"Bearer {create_access_token(resp_a.id, resp_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(resp_b.id, resp_b.role)}"},
        "headers_cand": {"Authorization": f"Bearer {create_access_token(cand.id, cand.role)}"},
        "storage": tmp_path / "uploads",
    }

    db.query(ProgramCourse).filter_by(program_id=prog.id).delete(synchronize_session=False)
    db.query(User).filter(User.id.in_([resp_a.id, resp_b.id, cand.id])).delete(
        synchronize_session=False
    )
    db.query(Program).filter_by(id=prog.id).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_a.id, inst_b.id])).delete(
        synchronize_session=False
    )
    db.commit()


def test_program_courses_crud_permissions_and_filtering(client, env):
    prog_id = env["prog"].id

    # Candidate and Responsable from another institution cannot mutate curriculum.
    course_payload = {
        "code": "ING101",
        "title": "Algorithmique avancée",
        "semester": "S1",
        "academic_year": "2026/2027",
        "credits": 6.0,
        "hours_lecture": 21.0,
        "hours_td_tp": 21.0,
        "description": "Complexité, graphes, programmation dynamique.",
        "competencies": ["Concevoir des algorithmes", "Analyser la complexité"],
        "is_required": True,
    }
    assert (
        client.post(f"/api/programs/{prog_id}/courses", json=course_payload, headers=env["headers_cand"]).status_code
        == 403
    )
    assert (
        client.post(f"/api/programs/{prog_id}/courses", json=course_payload, headers=env["headers_b"]).status_code
        == 403
    )

    created = client.post(
        f"/api/programs/{prog_id}/courses", json=course_payload, headers=env["headers_a"]
    )
    assert created.status_code == 201, created.text
    c_id = created.json()["id"]
    assert created.json()["hours_total"] == 42.0

    # Add optional S2 module.
    client.post(
        f"/api/programs/{prog_id}/courses",
        json={"title": "Sécurité des réseaux", "semester": "S2", "credits": 4.0, "is_required": False},
        headers=env["headers_a"],
    )

    listed_all = client.get(f"/api/programs/{prog_id}/courses")
    assert listed_all.status_code == 200
    assert len(listed_all.json()) == 2

    listed_req = client.get(f"/api/programs/{prog_id}/courses?required_only=true&semester=S1")
    assert len(listed_req.json()) == 1
    assert listed_req.json()[0]["code"] == "ING101"

    patched = client.patch(
        f"/api/programs/{prog_id}/courses/{c_id}",
        json={"credits": 5.0},
        headers=env["headers_a"],
    )
    assert patched.status_code == 200
    assert patched.json()["credits"] == 5.0

    deleted = client.delete(f"/api/programs/{prog_id}/courses/{c_id}", headers=env["headers_a"])
    assert deleted.status_code == 200
    assert deleted.json()["deleted_course_id"] == c_id


def test_import_program_courses_from_syllabus_pdf_and_clean_temp_file(client, env):
    pdf = fitz.open()
    page = pdf.new_page()
    lines = [
        ("Descriptif de matière : ING201 - Bases de données avancées", 16),
        ("Semestre 1", 12),
        ("Crédits : 5 ECTS | Volume horaire : 40h", 10),
        ("Compétences : Modélisation relationnelle; Optimisation SQL", 10),
        ("Contenu : Indexation, transactions ACID, NoSQL.", 10),
    ]
    y = 60
    for text, size in lines:
        page.insert_text((72, y), text, fontsize=size)
        y += 26
    pdf_bytes = pdf.tobytes()
    pdf.close()

    res = client.post(
        f"/api/programs/{env['prog'].id}/courses/import-document",
        headers=env["headers_a"],
        data={"academic_year": "2026/2027", "replace_existing": "true"},
        files={"file": ("maquette_ing.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["imported_count"] == 1
    assert body["courses"][0]["code"] == "ING201"
    assert body["courses"][0]["credits"] == 5.0
    assert body["courses"][0]["hours_total"] == 40.0

    # Ensure temporary import file was deleted after parsing.
    temp_dir = env["storage"] / f"catalog/program-{env['prog'].id}"
    assert not temp_dir.exists() or list(temp_dir.iterdir()) == []
