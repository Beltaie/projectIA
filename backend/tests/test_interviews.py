"""API tests for interview slots, booking confirmation, and conflict blocking (SA-75)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from models.application import Application, InterviewSlot
from models.catalog import Institution, Program
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env(db):
    inst_iit = Institution(code=f"II75{uuid4().hex[:3].upper()}", name_fr="IIT Test")
    inst_isb = Institution(code=f"IB75{uuid4().hex[:3].upper()}", name_fr="ISB Test")
    db.add_all([inst_iit, inst_isb])
    db.flush()

    prog_iit = Program(
        institution_id=inst_iit.id,
        code=f"ING-75-{uuid4().hex[:4].upper()}",
        name_fr="Cycle Ingénieur IA",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand75a-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Salma",
        last_name="Jarray",
        phone="+21621000001",
        institution_id=None,
    )
    cand_b = User(
        email=f"cand75b-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Youssef",
        last_name="Khelifi",
        phone="+21621000002",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp75-iit-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst_iit.id,
    )
    resp_isb = User(
        email=f"resp75-isb-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Sonia",
        last_name="Triki",
        institution_id=inst_isb.id,
    )
    db.add_all([prog_iit, cand_a, cand_b, resp_iit, resp_isb])
    db.flush()

    app_a_submitted = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_a.id,
        program_id=prog_iit.id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    app_b_submitted = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_b.id,
        program_id=prog_iit.id,
        academic_year="2026/2027",
        status="INTERVIEW_REQUIRED",
        submitted_at=datetime.now(timezone.utc),
    )
    app_a_draft = Application(
        application_number=f"APP-2025-{uuid4().hex[:6].upper()}",
        candidate_id=cand_a.id,
        program_id=prog_iit.id,
        academic_year="2025/2026",
        status="DRAFT",
    )
    db.add_all([app_a_submitted, app_b_submitted, app_a_draft])
    db.commit()

    yield {
        "inst_iit": inst_iit,
        "inst_isb": inst_isb,
        "prog_iit": prog_iit,
        "app_a": app_a_submitted,
        "app_a_draft": app_a_draft,
        "app_b": app_b_submitted,
        "resp_iit": resp_iit,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_iit": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
        "headers_isb": {"Authorization": f"Bearer {create_access_token(resp_isb.id, resp_isb.role)}"},
    }

    cand_ids = [cand_a.id, cand_b.id]
    user_ids = [cand_a.id, cand_b.id, resp_iit.id, resp_isb.id]
    db.query(InterviewSlot).filter(InterviewSlot.interviewer_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(Application).filter(Application.candidate_id.in_(cand_ids)).delete(
        synchronize_session=False
    )
    db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.query(Program).filter_by(id=prog_iit.id).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_iit.id, inst_isb.id])).delete(
        synchronize_session=False
    )
    db.commit()


def test_register_slots_overlap_past_and_permissions(client, env):
    t1 = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)
    t_past = datetime.now(timezone.utc) - timedelta(hours=2)

    assert client.post("/api/interviews/slots", json={"scheduled_at": t1.isoformat()}).status_code == 401
    assert (
        client.post(
            "/api/interviews/slots",
            headers=env["headers_a"],
            json={"scheduled_at": t1.isoformat()},
        ).status_code
        == 403
    )

    past_res = client.post(
        "/api/interviews/slots",
        headers=env["headers_iit"],
        json={"scheduled_at": t_past.isoformat()},
    )
    assert past_res.status_code == 400
    assert past_res.json()["error"]["code"] == "slot_in_past"

    # Responsable IIT cannot register slot for ISB.
    cross_inst = client.post(
        "/api/interviews/slots",
        headers=env["headers_iit"],
        json={"scheduled_at": t1.isoformat(), "institution_id": env["inst_isb"].id},
    )
    assert cross_inst.status_code == 403

    created = client.post(
        "/api/interviews/slots",
        headers=env["headers_iit"],
        json={
            "scheduled_at": t1.isoformat(),
            "duration_minutes": 30,
            "modality": "ONLINE",
            "location_or_link": "https://meet.jit.si/smartcampus-1",
        },
    )
    assert created.status_code == 201, created.text
    slot = created.json()
    assert slot["status"] == "AVAILABLE"
    assert slot["is_reserved"] is False
    assert slot["institution_id"] == env["inst_iit"].id

    # Overlapping slot (starts 15 minutes later during the 30-min window) rejected.
    overlap = client.post(
        "/api/interviews/slots",
        headers=env["headers_iit"],
        json={"scheduled_at": (t1 + timedelta(minutes=15)).isoformat(), "duration_minutes": 30},
    )
    assert overlap.status_code == 409
    assert overlap.json()["error"]["code"] == "slot_time_conflict"


def test_consult_confirm_and_automatically_block_reserved_slot(client, env):
    base_time = (datetime.now(timezone.utc) + timedelta(days=5)).replace(microsecond=0)
    bulk = client.post(
        "/api/interviews/slots/bulk",
        headers=env["headers_iit"],
        json={
            "slots": [
                {"scheduled_at": base_time.isoformat(), "modality": "ONLINE"},
                {"scheduled_at": (base_time + timedelta(hours=1)).isoformat(), "modality": "PRESENTIAL"},
            ]
        },
    )
    assert bulk.status_code == 201, bulk.text
    slot_1_id = bulk.json()[0]["id"]
    slot_2_id = bulk.json()[1]["id"]

    # Both candidates consult available slots filtered by program_id.
    avail = client.get(
        f"/api/interviews/slots?program_id={env['prog_iit'].id}",
        headers=env["headers_a"],
    )
    assert avail.status_code == 200
    assert [s["id"] for s in avail.json()] == [slot_1_id, slot_2_id]

    # Draft application is ineligible for booking.
    draft_attempt = client.post(
        f"/api/interviews/slots/{slot_1_id}/confirm",
        headers=env["headers_a"],
        json={"application_id": env["app_a_draft"].id},
    )
    assert draft_attempt.status_code == 409
    assert draft_attempt.json()["error"]["code"] == "application_not_eligible_for_interview"

    # Candidate A confirms slot 1 -> CONFIRMED & reserved.
    confirmed = client.post(
        f"/api/interviews/slots/{slot_1_id}/confirm",
        headers=env["headers_a"],
        json={"application_id": env["app_a"].id, "interview_notes": "Disponible en ligne."},
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "CONFIRMED"
    assert body["status_label"] == "Confirmé"
    assert body["is_reserved"] is True
    assert body["application_id"] == env["app_a"].id
    assert body["booked_at"] is not None

    # Available slots list automatically excludes slot 1 now.
    avail_after = client.get(
        f"/api/interviews/slots?program_id={env['prog_iit'].id}",
        headers=env["headers_b"],
    ).json()
    assert [s["id"] for s in avail_after] == [slot_2_id]

    # Candidate B tries to confirm already-reserved slot 1 -> automatically blocked with 409!
    double_book = client.post(
        f"/api/interviews/slots/{slot_1_id}/confirm",
        headers=env["headers_b"],
        json={"application_id": env["app_b"].id},
    )
    assert double_book.status_code == 409
    assert double_book.json()["error"]["code"] == "slot_already_reserved"

    # When querying available_only=false, slot 1 is marked reserved and hides Candidate A's private details from Candidate B.
    all_for_b = client.get("/api/interviews/slots?available_only=false", headers=env["headers_b"]).json()
    reserved_view = next(s for s in all_for_b if s["id"] == slot_1_id)
    assert reserved_view["is_reserved"] is True
    assert reserved_view["application_id"] is None
    assert reserved_view["interview_notes"] is None

    # Candidate A cannot double-book a second slot for the same active application.
    second_for_same_app = client.post(
        f"/api/interviews/slots/{slot_2_id}/confirm",
        headers=env["headers_a"],
        json={"application_id": env["app_a"].id},
    )
    assert second_for_same_app.status_code == 409
    assert second_for_same_app.json()["error"]["code"] == "application_already_has_interview"

    # Candidate A lists own appointments via /api/interviews/me.
    my_interviews = client.get("/api/interviews/me", headers=env["headers_a"]).json()
    assert len(my_interviews) == 1
    assert my_interviews[0]["id"] == slot_1_id


def test_cancel_releases_slot_direct_schedule_and_status_updates(client, env):
    slot_time = (datetime.now(timezone.utc) + timedelta(days=6)).replace(microsecond=0)
    slot_id = client.post(
        "/api/interviews/slots",
        headers=env["headers_iit"],
        json={"scheduled_at": slot_time.isoformat(), "mode": "en_ligne"},
    ).json()["id"]

    # Cannot delete after confirmation; cancelling releases future slot back to AVAILABLE.
    assert (
        client.post(
            f"/api/interviews/slots/{slot_id}/confirm",
            headers=env["headers_a"],
            json={"application_id": env["app_a"].id},
        ).status_code
        == 200
    )
    assert client.delete(f"/api/interviews/slots/{slot_id}", headers=env["headers_iit"]).status_code == 409
    assert client.post(f"/api/interviews/slots/{slot_id}/cancel", headers=env["headers_b"]).status_code == 403

    released = client.post(f"/api/interviews/slots/{slot_id}/cancel", headers=env["headers_a"])
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "AVAILABLE"
    assert released.json()["is_reserved"] is False
    assert released.json()["application_id"] is None

    # Now Candidate B can book the released slot!
    rebooked = client.post(
        f"/api/interviews/slots/{slot_id}/confirm",
        headers=env["headers_b"],
        json={"application_id": env["app_b"].id},
    )
    assert rebooked.status_code == 200
    assert rebooked.json()["application_id"] == env["app_b"].id

    # Responsable marks completed with notes.
    done = client.patch(
        f"/api/interviews/{slot_id}",
        headers=env["headers_iit"],
        json={"status": "termine", "result_notes": "Très bon profil technique."},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "COMPLETED"
    assert done.json()["interview_notes"] == "Très bon profil technique."

    # Responsable can directly schedule an interview for Candidate A too.
    direct = client.post(
        "/api/interviews",
        headers=env["headers_iit"],
        json={
            "application_id": env["app_a"].id,
            "scheduled_at": (slot_time + timedelta(days=1)).isoformat(),
            "mode": "presentiel",
            "location_or_link": "Salle B12 - IIT Sfax",
        },
    )
    assert direct.status_code == 201, direct.text
    assert direct.json()["modality"] == "PRESENTIAL"
    assert direct.json()["status"] == "SCHEDULED"

    # Responsable ISB cannot see IIT interviews.
    assert client.get("/api/interviews", headers=env["headers_isb"]).json() == []

    # Delete an unreserved slot works cleanly.
    open_slot = client.post(
        "/api/interviews/slots",
        headers=env["headers_iit"],
        json={"scheduled_at": (slot_time + timedelta(days=2)).isoformat()},
    ).json()["id"]
    assert client.delete(f"/api/interviews/slots/{open_slot}", headers=env["headers_iit"]).status_code == 200
