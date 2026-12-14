"""API and orchestration tests for SA-76 (progressive pre-registration & interview booking via Agent)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from models.agent import AgentConversationState, AgentPendingConfirmation, AgentToolConfig
from models.application import Application, InterviewSlot
from models.catalog import Institution, Program
from models.user import CandidateProfile, User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env76(db):
    tag = uuid4().hex[:4].upper()
    inst_iit = Institution(code=f"II{tag}", name_fr="IIT Sfax Test")
    db.add(inst_iit)
    db.flush()

    prog1 = Program(
        institution_id=inst_iit.id,
        code=f"L76I{tag}",
        name_fr="Licence Informatique SA76",
        track="LICENCE",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    prog2 = Program(
        institution_id=inst_iit.id,
        code=f"M76D{tag}",
        name_fr="Master Data Science SA76",
        track="AUTRE",
        duration_years=2,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand76a-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Amine",
        last_name="Ben Salah",
        phone=None,
        institution_id=None,
    )
    cand_b = User(
        email=f"cand76b-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Nour",
        last_name="Gharbi",
        phone="+21620111222",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp76-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Hedi",
        last_name="Kammoun",
        institution_id=inst_iit.id,
    )
    db.add_all([prog1, prog2, cand_a, cand_b, resp_iit])
    db.commit()

    yield {
        "inst": inst_iit,
        "prog1": prog1,
        "prog2": prog2,
        "cand_a": cand_a,
        "cand_b": cand_b,
        "resp": resp_iit,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_resp": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
    }

    user_ids = [cand_a.id, cand_b.id, resp_iit.id]
    session_keys = [f"user:{cand_a.id}", f"user:{cand_b.id}", f"user:{resp_iit.id}"]
    db.query(AgentPendingConfirmation).filter(AgentPendingConfirmation.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(AgentConversationState).filter(AgentConversationState.session_key.in_(session_keys)).delete(
        synchronize_session=False
    )
    db.query(InterviewSlot).filter(InterviewSlot.interviewer_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(Application).filter(Application.candidate_id.in_(user_ids)).delete(synchronize_session=False)
    db.query(CandidateProfile).filter(CandidateProfile.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(AgentToolConfig).filter(AgentToolConfig.updated_by.in_(user_ids)).update(
        {"updated_by": None}, synchronize_session=False
    )
    db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.query(Program).filter(Program.id.in_([prog1.id, prog2.id])).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=inst_iit.id).delete(synchronize_session=False)
    db.commit()


def test_sa76_progressive_preregister_collection_recap_and_confirm(client, db, env76):
    prog_code = env76["prog1"].code
    headers = env76["headers_a"]

    # Turn 1: Intent without program -> asks for program and saves workflow state.
    r1 = client.post("/api/agent/ask", headers=headers, json={"query": "Je veux me préinscrire"})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["intent"] == "pre_register"
    assert d1["needs_clarification"] is True
    assert "program_code" in d1["missing_profile_fields"]
    assert d1["pending_confirmation"] is None

    # Turn 2: Provide program via licence label -> prepares recap + pending confirmation, highlights missing fields.
    r2 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": f"pour la licence {prog_code} en 2026"},
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["intent"] == "pre_register"
    assert d2["pending_confirmation"] is not None
    assert d2["pending_confirmation"]["tool_name"] == "pre_register"
    assert d2["workflow_summary"]["program_code"] == prog_code
    assert set(["phone", "bac_type", "bac_year", "bac_average", "current_level"]).issubset(
        set(d2["missing_profile_fields"])
    )

    # Turn 3: Candidate supplies details progressively before confirming.
    r3 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={
            "query": "Mon téléphone est +21622445566, bac maths 2024 moyenne 15.5, niveau Terminale",
        },
    )
    assert r3.status_code == 200, r3.text
    d3 = r3.json()
    assert d3["intent"] == "pre_register"
    assert d3["missing_profile_fields"] == []
    assert d3["pending_confirmation"] is not None
    summary = d3["pending_confirmation"]["summary"]
    assert prog_code in summary
    assert "+21622445566" in summary
    assert "15.5/20" in summary

    # Turn 4: Confirm via dedicated endpoint -> creates SUBMITTED application & syncs profile.
    conf = client.post(
        "/api/agent/confirm",
        headers=headers,
        json={
            "confirmation_token": d3["pending_confirmation"]["confirmation_token"],
            "decision": "confirm",
        },
    )
    assert conf.status_code == 200, conf.text
    cjson = conf.json()
    assert cjson["status"] == "confirmed"
    assert cjson["tool_name"] == "pre_register"
    assert cjson["application"]["program_code"] == prog_code
    assert cjson["application"]["academic_year"] == "2026/2027"
    assert cjson["application"]["status"] == "SUBMITTED"
    assert cjson["interview"] is None

    apps = client.get("/api/applications/me", headers=headers)
    assert apps.status_code == 200
    assert any(a["program"]["code"] == prog_code and a["status"] == "SUBMITTED" for a in apps.json())

    db.expire_all()
    cand = db.get(User, env76["cand_a"].id)
    assert cand.phone == "+21622445566"
    prof = db.query(CandidateProfile).filter_by(user_id=cand.id).first()
    assert prof is not None
    assert prof.bac_year == 2024
    assert float(prof.bac_average) == pytest.approx(15.5)
    assert prof.current_level == "Terminale"

    state = db.get(AgentConversationState, f"user:{cand.id}")
    assert state is not None
    assert state.awaiting is None
    assert state.workflow_json == "{}"


def test_sa76_preregister_draft_then_promote_to_submitted(client, env76):
    prog_code = env76["prog2"].code
    headers = env76["headers_b"]

    r1 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": f"Je souhaite me préinscrire en {prog_code} en brouillon pour 2026"},
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["workflow_summary"]["save_as_draft"] is True
    tok1 = d1["pending_confirmation"]["confirmation_token"]

    c1 = client.post("/api/agent/confirm", headers=headers, json={"confirmation_token": tok1, "decision": "confirm"})
    assert c1.status_code == 200, c1.text
    assert c1.json()["application"]["status"] == "DRAFT"

    # Re-asking to submit promotes existing DRAFT -> SUBMITTED without creating a duplicate.
    r2 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": f"Je veux me préinscrire en {prog_code} pour 2026"},
    )
    assert r2.status_code == 200, r2.text
    tok2 = r2.json()["pending_confirmation"]["confirmation_token"]
    c2 = client.post("/api/agent/confirm", headers=headers, json={"confirmation_token": tok2, "decision": "confirm"})
    assert c2.status_code == 200, c2.text
    assert c2.json()["status"] == "confirmed"
    assert c2.json()["application"]["status"] == "SUBMITTED"


def test_sa76_consult_interview_slots_for_candidate_and_blocked_for_guest(client, env76):
    t1 = (datetime.now(timezone.utc) + timedelta(days=4)).replace(microsecond=0)
    t2 = t1 + timedelta(hours=2)

    s_online = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={
            "scheduled_at": t1.isoformat(),
            "duration_minutes": 30,
            "modality": "ONLINE",
            "program_id": env76["prog1"].id,
            "location_or_link": "https://meet.jit.si/sa76-slot-1",
        },
    )
    s_pres = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={
            "scheduled_at": t2.isoformat(),
            "duration_minutes": 30,
            "modality": "PRESENTIAL",
            "program_id": env76["prog1"].id,
            "location_or_link": "Salle A2",
        },
    )
    assert s_online.status_code == 201 and s_pres.status_code == 201

    # Guest cannot consult candidate interview slots.
    guest_res = client.post(
        "/api/agent/ask",
        json={"query": "Quels sont les créneaux d'entretien disponibles ?", "session_id": f"s76-{uuid4().hex[:6]}"},
    )
    assert guest_res.status_code == 200
    gjson = guest_res.json()
    assert gjson["refused"] is True
    assert gjson["tool_calls"][0]["tool_name"] == "interview_slots_list"
    assert gjson["tool_calls"][0]["status"] == "blocked"
    assert gjson["available_slots"] == []

    # Candidate gets filtered ONLINE slots.
    cand_res = client.post(
        "/api/agent/ask",
        headers=env76["headers_a"],
        json={"query": f"Quels sont les créneaux d'entretien disponibles en ligne pour {env76['prog1'].code} ?"},
    )
    assert cand_res.status_code == 200, cand_res.text
    cjson = cand_res.json()
    assert cjson["intent"] == "interview_slots_list"
    assert cjson["tool_calls"][0]["status"] == "executed"
    assert len(cjson["available_slots"]) == 1
    assert cjson["available_slots"][0]["id"] == s_online.json()["id"]
    assert cjson["available_slots"][0]["modality"] == "ONLINE"


def test_sa76_book_interview_multiturn_selection_and_confirmation(client, db, env76):
    headers = env76["headers_a"]
    t1 = (datetime.now(timezone.utc) + timedelta(days=5)).replace(microsecond=0)
    t2 = t1 + timedelta(hours=3)
    s1 = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={"scheduled_at": t1.isoformat(), "duration_minutes": 30, "modality": "ONLINE", "program_id": env76["prog1"].id},
    ).json()
    s2 = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={"scheduled_at": t2.isoformat(), "duration_minutes": 45, "modality": "PRESENTIAL", "program_id": env76["prog1"].id},
    ).json()

    # Step 0: Candidate without submitted application is guided to pre-register first.
    no_app = client.post("/api/agent/ask", headers=headers, json={"query": "Je veux réserver un entretien"})
    assert no_app.status_code == 200
    assert no_app.json()["intent"] == "book_interview"
    assert no_app.json()["needs_clarification"] is True
    assert "application_id" in no_app.json()["missing_profile_fields"]

    # Create two eligible applications so disambiguation is exercised too.
    app1 = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=env76["cand_a"].id,
        program_id=env76["prog1"].id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    app2 = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=env76["cand_a"].id,
        program_id=env76["prog2"].id,
        academic_year="2026/2027",
        status="INTERVIEW_REQUIRED",
        submitted_at=datetime.now(timezone.utc),
    )
    db.add_all([app1, app2])
    db.commit()

    # Turn 1: Multiple applications -> asks which application.
    r1 = client.post("/api/agent/ask", headers=headers, json={"query": "Je veux réserver un rendez-vous d'entretien"})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["needs_clarification"] is True
    assert "application_id" in d1["missing_profile_fields"]
    assert app1.application_number in d1["answer"]

    # Turn 2: Identify app1 -> lists available slots for prog1.
    r2 = client.post("/api/agent/ask", headers=headers, json={"query": f"Pour mon dossier {app1.application_number}"})
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["intent"] == "book_interview"
    assert d2["needs_clarification"] is True
    assert d2["missing_profile_fields"] == ["slot_id"]
    slot_ids = {s["id"] for s in d2["available_slots"]}
    assert {s1["id"], s2["id"]}.issubset(slot_ids)

    # Turn 3: Reply with bare slot ID -> generates booking recap & confirmation token.
    r3 = client.post("/api/agent/ask", headers=headers, json={"query": str(s1["id"])})
    assert r3.status_code == 200, r3.text
    d3 = r3.json()
    assert d3["intent"] == "book_interview"
    assert d3["pending_confirmation"] is not None
    assert d3["pending_confirmation"]["tool_name"] == "book_interview"
    assert f"#{s1['id']}" in d3["pending_confirmation"]["summary"]
    assert d3["workflow_summary"]["slot_id"] == s1["id"]

    # Turn 4: Confirm booking -> persists reservation and clears awaiting state.
    conf = client.post(
        "/api/agent/confirm",
        headers=headers,
        json={"confirmation_token": d3["pending_confirmation"]["confirmation_token"], "decision": "confirm"},
    )
    assert conf.status_code == 200, conf.text
    cjson = conf.json()
    assert cjson["status"] == "confirmed"
    assert cjson["tool_name"] == "book_interview"
    assert cjson["interview"]["id"] == s1["id"]
    assert cjson["interview"]["status"] == "CONFIRMED"
    assert cjson["interview"]["is_reserved"] is True
    assert cjson["interview"]["application_id"] == app1.id

    my_slots = client.get("/api/interviews/me", headers=headers)
    assert my_slots.status_code == 200
    assert any(
        item["id"] == s1["id"] and item["status"] == "CONFIRMED" and item["is_reserved"] is True
        for item in my_slots.json()
    )

    db.expire_all()
    state = db.get(AgentConversationState, f"user:{env76['cand_a'].id}")
    assert state is not None
    assert state.awaiting is None


def test_sa76_booking_conflict_cancels_token_and_blocks_double_booking(client, db, env76):
    t1 = (datetime.now(timezone.utc) + timedelta(days=6)).replace(microsecond=0)
    t2 = t1 + timedelta(hours=2)
    slot_target = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={"scheduled_at": t1.isoformat(), "duration_minutes": 30, "modality": "ONLINE", "program_id": env76["prog1"].id},
    ).json()
    slot_backup = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={"scheduled_at": t2.isoformat(), "duration_minutes": 30, "modality": "ONLINE", "program_id": env76["prog1"].id},
    ).json()

    app_a = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=env76["cand_a"].id,
        program_id=env76["prog1"].id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    app_b = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=env76["cand_b"].id,
        program_id=env76["prog1"].id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    db.add_all([app_a, app_b])
    db.commit()

    # Candidate A prepares booking for slot_target.
    prep = client.post(
        "/api/agent/ask",
        headers=env76["headers_a"],
        json={"query": f"Je veux réserver le créneau #{slot_target['id']} pour {env76['prog1'].code}"},
    )
    assert prep.status_code == 200, prep.text
    token_a = prep.json()["pending_confirmation"]["confirmation_token"]

    # Candidate B books slot_target before Candidate A confirms.
    book_b = client.post(
        f"/api/interviews/slots/{slot_target['id']}/confirm",
        headers=env76["headers_b"],
        json={"application_id": app_b.id},
    )
    assert book_b.status_code == 200, book_b.text

    # Candidate A confirm must fail cleanly with 409 and cancel pending token.
    conf_a = client.post(
        "/api/agent/confirm",
        headers=env76["headers_a"],
        json={"confirmation_token": token_a, "decision": "confirm"},
    )
    assert conf_a.status_code == 409
    assert conf_a.json()["error"]["code"] == "slot_already_reserved"

    db.expire_all()
    rec = db.get(AgentPendingConfirmation, token_a)
    assert rec is not None
    assert rec.status == "CANCELLED"

    # Re-asking for the already taken slot warns unavailability and suggests slot_backup.
    retry = client.post(
        "/api/agent/ask",
        headers=env76["headers_a"],
        json={"query": f"Je veux réserver le créneau #{slot_target['id']}"},
    )
    assert retry.status_code == 200
    rjson = retry.json()
    assert rjson["pending_confirmation"] is None
    assert rjson["needs_clarification"] is True
    assert rjson["tool_calls"][0]["details"] == "slot_unavailable"
    assert any(s["id"] == slot_backup["id"] for s in rjson["available_slots"])


def test_sa76_mutating_guardrail_config_and_disable_enforcement(client, db, env76):
    # book_interview is mutating: cannot disable confirmation or allow INVITE.
    bad_conf = client.put(
        "/api/agent/config",
        headers=env76["headers_resp"],
        json={"tools": [{"tool_name": "book_interview", "requires_confirmation": False}]},
    )
    assert bad_conf.status_code == 400

    bad_guest = client.put(
        "/api/agent/config",
        headers=env76["headers_resp"],
        json={"tools": [{"tool_name": "book_interview", "allowed_roles": ["INVITE", "CANDIDAT"]}]},
    )
    assert bad_guest.status_code == 400

    t1 = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0)
    slot = client.post(
        "/api/interviews/slots",
        headers=env76["headers_resp"],
        json={"scheduled_at": t1.isoformat(), "duration_minutes": 30, "modality": "ONLINE", "program_id": env76["prog1"].id},
    ).json()
    app = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=env76["cand_a"].id,
        program_id=env76["prog1"].id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    db.add(app)
    db.commit()

    prep = client.post(
        "/api/agent/ask",
        headers=env76["headers_a"],
        json={"query": f"Je veux réserver le créneau #{slot['id']}"},
    )
    token = prep.json()["pending_confirmation"]["confirmation_token"]

    try:
        disable = client.put(
            "/api/agent/config",
            headers=env76["headers_resp"],
            json={"tools": [{"tool_name": "book_interview", "is_enabled": False}]},
        )
        assert disable.status_code == 200

        blocked_confirm = client.post(
            "/api/agent/confirm",
            headers=env76["headers_a"],
            json={"confirmation_token": token, "decision": "confirm"},
        )
        assert blocked_confirm.status_code == 403
        assert blocked_confirm.json()["error"]["code"] == "agent_tool_not_allowed"
    finally:
        client.put(
            "/api/agent/config",
            headers=env76["headers_resp"],
            json={
                "tools": [
                    {
                        "tool_name": "book_interview",
                        "is_enabled": True,
                        "requires_confirmation": True,
                        "allowed_roles": ["CANDIDAT"],
                    }
                ]
            },
        )
