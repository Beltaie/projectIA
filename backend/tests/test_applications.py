"""API tests for candidate pre-registration and draft/submit lifecycle (SA-74)."""

from uuid import uuid4

import pytest

from models.application import Application, ApplicationReview
from models.catalog import Institution, Program
from models.user import CandidateProfile, User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env(db):
    inst_iit = Institution(code=f"APPIIT{uuid4().hex[:3].upper()}", name_fr="IIT Test")
    inst_isb = Institution(code=f"APPISB{uuid4().hex[:3].upper()}", name_fr="ISB Test")
    db.add_all([inst_iit, inst_isb])
    db.flush()

    prog_1 = Program(
        institution_id=inst_iit.id,
        code=f"LIC-APP1-{uuid4().hex[:4].upper()}",
        name_fr="Licence Informatique",
        track="LICENCE",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    prog_2 = Program(
        institution_id=inst_iit.id,
        code=f"ING-APP2-{uuid4().hex[:4].upper()}",
        name_fr="Cycle Ingénieur IA",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    prog_inactive = Program(
        institution_id=inst_iit.id,
        code=f"OLD-APP3-{uuid4().hex[:4].upper()}",
        name_fr="Ancienne Formation",
        track="AUTRE",
        duration_years=1,
        language_of_instruction="FR",
        is_active=False,
    )
    cand_a = User(
        email=f"cand74a-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Ines",
        last_name="Ben Salem",
        phone=None,
        institution_id=None,
    )
    cand_b = User(
        email=f"cand74b-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Omar",
        last_name="Mansour",
        phone="+21622000111",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp74-iit-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst_iit.id,
    )
    resp_isb = User(
        email=f"resp74-isb-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Sonia",
        last_name="Triki",
        institution_id=inst_isb.id,
    )
    db.add_all([prog_1, prog_2, prog_inactive, cand_a, cand_b, resp_iit, resp_isb])
    db.commit()

    yield {
        "prog_1": prog_1,
        "prog_2": prog_2,
        "prog_inactive": prog_inactive,
        "cand_a": cand_a,
        "cand_b": cand_b,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_iit": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
        "headers_isb": {"Authorization": f"Bearer {create_access_token(resp_isb.id, resp_isb.role)}"},
    }

    cand_ids = [cand_a.id, cand_b.id]
    app_ids = [
        row.id for row in db.query(Application.id).filter(Application.candidate_id.in_(cand_ids)).all()
    ]
    if app_ids:
        db.query(ApplicationReview).filter(ApplicationReview.application_id.in_(app_ids)).delete(
            synchronize_session=False
        )
        db.query(Application).filter(Application.id.in_(app_ids)).delete(synchronize_session=False)
    db.query(CandidateProfile).filter(CandidateProfile.user_id.in_(cand_ids)).delete(
        synchronize_session=False
    )
    db.query(User).filter(
        User.id.in_([cand_a.id, cand_b.id, resp_iit.id, resp_isb.id])
    ).delete(synchronize_session=False)
    db.query(Program).filter(
        Program.id.in_([prog_1.id, prog_2.id, prog_inactive.id])
    ).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_iit.id, inst_isb.id])).delete(
        synchronize_session=False
    )
    db.commit()


def test_draft_save_missing_fields_validation_and_submit_lifecycle(client, env):
    # Save partial draft without phone or bac profile.
    res_draft = client.post(
        "/api/applications",
        headers=env["headers_a"],
        json={
            "program_id": env["prog_1"].id,
            "academic_year": "2026/2027",
            "motivation_text": "Intéressée par le développement logiciel.",
        },
    )
    assert res_draft.status_code == 201, res_draft.text
    draft = res_draft.json()
    app_id = draft["id"]
    assert draft["status"] == "DRAFT"
    assert draft["status_label"] == "Brouillon"
    assert draft["application_number"].startswith("APP-2026-")
    assert draft["is_ready_to_submit"] is False
    assert set(draft["missing_required_fields"]) == {
        "phone",
        "bac_type",
        "bac_year",
        "bac_average",
        "current_level",
    }

    # Submitting incomplete draft fails cleanly with list of missing mandatory fields.
    bad_submit = client.post(f"/api/applications/{app_id}/submit", headers=env["headers_a"])
    assert bad_submit.status_code == 400
    err = bad_submit.json()["error"]
    assert err["code"] == "missing_required_fields"
    assert "phone" in err["details"]["missing_fields"]
    assert "bac_type" in err["details"]["missing_fields"]

    # Complete missing fields and switch chosen formation while still in DRAFT (also testing aliases).
    patched = client.patch(
        f"/api/applications/{app_id}",
        headers=env["headers_a"],
        json={
            "program_id": env["prog_2"].id,
            "phone": "+21698765432",
            "bac_section": "Mathématiques",
            "bac_year": 2024,
            "bac_average": 15.75,
            "current_level": "Bac+2",
            "target_campus": "IIT",
            "career_objective": "Ingénieur IA",
            "notes": "Motivation mise à jour.",
        },
    )
    assert patched.status_code == 200, patched.text
    patched_body = patched.json()
    assert patched_body["program_id"] == env["prog_2"].id
    assert patched_body["motivation_text"] == "Motivation mise à jour."
    assert patched_body["candidate"]["phone"] == "+21698765432"
    assert patched_body["candidate"]["bac_type"] == "Mathématiques"
    assert patched_body["candidate"]["bac_average"] == 15.75
    assert patched_body["is_ready_to_submit"] is True
    assert patched_body["missing_required_fields"] == []

    # Now submit succeeds and transitions DRAFT -> SUBMITTED.
    submitted = client.post(f"/api/applications/{app_id}/submit", headers=env["headers_a"])
    assert submitted.status_code == 200, submitted.text
    sub_body = submitted.json()
    assert sub_body["status"] == "SUBMITTED"
    assert sub_body["status_label"] == "Soumise"
    assert sub_body["submitted_at"] is not None

    # Submitted application cannot be modified or deleted by candidate.
    assert (
        client.patch(
            f"/api/applications/{app_id}",
            headers=env["headers_a"],
            json={"motivation_text": "Late edit"},
        ).status_code
        == 409
    )
    assert client.delete(f"/api/applications/{app_id}", headers=env["headers_a"]).status_code == 409


def test_direct_submit_atomicity_duplicates_and_inactive_program(client, env):
    # Direct submit with missing profile fails atomically (no row created).
    failed_direct = client.post(
        "/api/applications",
        headers=env["headers_b"],
        json={"program_id": env["prog_1"].id, "submit": True},
    )
    assert failed_direct.status_code == 400
    assert failed_direct.json()["error"]["code"] == "missing_required_fields"
    assert client.get("/api/applications/me", headers=env["headers_b"]).json() == []

    # Direct submit with full mandatory info succeeds.
    ok_direct = client.post(
        "/api/applications",
        headers=env["headers_b"],
        json={
            "program_id": env["prog_1"].id,
            "academic_year": "2026/2027",
            "bac_type": "Sciences Expérimentales",
            "bac_year": 2025,
            "bac_average": 14.2,
            "current_level": "Terminale",
            "submit": True,
        },
    )
    assert ok_direct.status_code == 201, ok_direct.text
    assert ok_direct.json()["status"] == "SUBMITTED"

    # Duplicate application for same program & year rejected with 409.
    dup = client.post(
        "/api/applications",
        headers=env["headers_b"],
        json={"program_id": env["prog_1"].id, "academic_year": "2026/2027"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "application_already_exists"

    # Inactive program rejected.
    inactive = client.post(
        "/api/applications",
        headers=env["headers_b"],
        json={"program_id": env["prog_inactive"].id, "academic_year": "2026/2027"},
    )
    assert inactive.status_code == 400
    assert inactive.json()["error"]["code"] == "inactive_program"


def test_cancel_reactivation_draft_delete_and_permissions(client, db, env):
    assert client.post("/api/applications", json={"program_id": env["prog_1"].id}).status_code == 401
    assert (
        client.post(
            "/api/applications",
            headers=env["headers_iit"],
            json={"program_id": env["prog_1"].id},
        ).status_code
        == 403
    )

    # Create draft, then delete it.
    d1 = client.post(
        "/api/applications",
        headers=env["headers_a"],
        json={"program_id": env["prog_1"].id, "academic_year": "2026/2027"},
    ).json()["id"]
    assert client.delete(f"/api/applications/{d1}", headers=env["headers_b"]).status_code == 403
    assert client.delete(f"/api/applications/{d1}", headers=env["headers_a"]).status_code == 200
    assert client.get(f"/api/applications/{d1}", headers=env["headers_a"]).status_code == 404

    # Create draft -> hidden from Responsable -> cancel -> re-apply reactivates cleanly.
    d2 = client.post(
        "/api/applications",
        headers=env["headers_a"],
        json={"program_id": env["prog_1"].id, "academic_year": "2026/2027"},
    ).json()["id"]
    assert client.get("/api/applications", headers=env["headers_iit"]).json() == []
    assert client.get(f"/api/applications/{d2}", headers=env["headers_iit"]).status_code == 409

    cancelled = client.post(f"/api/applications/{d2}/cancel", headers=env["headers_a"])
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    recreated = client.post(
        "/api/applications",
        headers=env["headers_a"],
        json={
            "program_id": env["prog_1"].id,
            "academic_year": "2026/2027",
            "phone": "+21655111222",
            "bac_type": "Technique",
            "bac_year": 2025,
            "bac_average": 13.5,
            "current_level": "Bac",
            "submit": True,
        },
    )
    assert recreated.status_code == 201, recreated.text
    assert recreated.json()["id"] == d2
    assert recreated.json()["status"] == "SUBMITTED"

    # Institution scoping on review: IIT Responsable sees it and can accept; ISB Responsable gets 403.
    assert [a["id"] for a in client.get("/api/applications", headers=env["headers_iit"]).json()] == [d2]
    assert client.get("/api/applications", headers=env["headers_isb"]).json() == []
    assert (
        client.patch(
            f"/api/applications/{d2}/status",
            headers=env["headers_isb"],
            json={"status": "ACCEPTED"},
        ).status_code
        == 403
    )

    accepted = client.patch(
        f"/api/applications/{d2}/status",
        headers=env["headers_iit"],
        json={"status": "ACCEPTED", "comments": "Dossier retenu.", "score": 16.5},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "ACCEPTED"
    assert db.query(ApplicationReview).filter_by(application_id=d2).count() == 1
