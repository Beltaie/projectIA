"""API, LLM-fallback, progression, and agent orchestration tests for interactive interviews (SA-79)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from core.errors import AppError
from models.agent import AgentConversationState, AgentPendingConfirmation
from models.application import Application, InterviewSlot
from models.catalog import Institution, Program, ProgramCourse
from models.interview_bank import (
    InterviewEvaluationCriterion,
    InterviewQuestion,
    InterviewQuestionCriterion,
)
from models.interview_session import InteractiveInterviewSession, InterviewSessionTurn
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env79(db):
    tag = uuid4().hex[:4].upper()
    inst_iit = Institution(code=f"I79{tag}", name_fr="IIT Sfax SA79")
    inst_isb = Institution(code=f"B79{tag}", name_fr="ISB Sfax SA79")
    db.add_all([inst_iit, inst_isb])
    db.flush()

    prog_bank = Program(
        institution_id=inst_iit.id,
        code=f"ING79{tag}",
        name_fr="Cycle Ingénieur GLID",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    prog_gen = Program(
        institution_id=inst_iit.id,
        code=f"LIC79{tag}",
        name_fr="Licence Informatique Appliquée",
        track="LICENCE",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand79a-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Yassine",
        last_name="Ben Amor",
        phone="+21622000791",
        institution_id=None,
    )
    cand_b = User(
        email=f"cand79b-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Meriem",
        last_name="Kallel",
        phone="+21622000792",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp79-iit-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst_iit.id,
    )
    resp_isb = User(
        email=f"resp79-isb-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Sonia",
        last_name="Triki",
        institution_id=inst_isb.id,
    )
    db.add_all([prog_bank, prog_gen, cand_a, cand_b, resp_iit, resp_isb])
    db.flush()

    # Course + criterion on prog_gen so adaptive/LLM generation stays grounded.
    db.add(
        ProgramCourse(
            program_id=prog_gen.id,
            code="INF-ALGO",
            title="Structures de données et Algorithmique",
            competencies=["Complexité", "Graphes", "Récursivité"],
            is_required=True,
        )
    )
    db.add(
        InterviewEvaluationCriterion(
            program_id=prog_gen.id,
            code="ALGO",
            name="Raisonnement algorithmique",
            description="Capacité à analyser un problème et choisir une structure adaptée.",
            max_score=10.0,
            weight=2.0,
            is_active=True,
        )
    )

    # Bank questions for prog_bank across difficulties and types.
    q1 = InterviewQuestion(
        program_id=prog_bank.id,
        topic="Motivation",
        question_text="Pourquoi avez-vous choisi le cycle ingénieur GLID ?",
        reference_answer="Projet cohérent en génie logiciel et intérêt pour l'architecture logicielle.",
        key_points=["Projet professionnel", "Architecture logicielle"],
        difficulty="EASY",
        question_type="MOTIVATION",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    q2 = InterviewQuestion(
        program_id=prog_bank.id,
        topic="Bases de données",
        question_text="À quoi sert un index B-Tree dans une base relationnelle ?",
        reference_answer="Il accélère les recherches et tris au prix d'un surcoût en écriture.",
        key_points=["Accélération SELECT", "Compromis écriture"],
        difficulty="MEDIUM",
        question_type="TECHNICAL",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    q3 = InterviewQuestion(
        program_id=prog_bank.id,
        topic="Conception système",
        question_text="Comment diagnostiquer une API FastAPI qui devient lente sous forte charge ?",
        reference_answer="Profiler les requêtes SQL, éviter les appels bloquants async, mesurer p95.",
        key_points=["Requêtes SQL", "Async bloquant", "Monitoring latence"],
        difficulty="HARD",
        question_type="CASE_STUDY",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    db.add_all([q1, q2, q3])

    app_draft = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_b.id,
        program_id=prog_bank.id,
        academic_year="2026/2027",
        status="DRAFT",
    )
    app_a_bank = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_a.id,
        program_id=prog_bank.id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    app_a_gen = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_a.id,
        program_id=prog_gen.id,
        academic_year="2026/2027",
        status="INTERVIEW_REQUIRED",
        submitted_at=datetime.now(timezone.utc),
    )
    db.add_all([app_draft, app_a_bank, app_a_gen])
    db.flush()

    confirmed_slot = InterviewSlot(
        application_id=app_a_bank.id,
        interviewer_id=resp_iit.id,
        institution_id=inst_iit.id,
        scheduled_at=(datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0),
        duration_minutes=30,
        modality="ONLINE",
        status="CONFIRMED",
        booked_at=datetime.now(timezone.utc),
    )
    db.add(confirmed_slot)
    db.commit()

    yield {
        "prog_bank": prog_bank,
        "prog_gen": prog_gen,
        "app_draft": app_draft,
        "app_a_bank": app_a_bank,
        "app_a_gen": app_a_gen,
        "slot": confirmed_slot,
        "cand_a": cand_a,
        "cand_b": cand_b,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_iit": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
        "headers_isb": {"Authorization": f"Bearer {create_access_token(resp_isb.id, resp_isb.role)}"},
    }

    user_ids = [cand_a.id, cand_b.id, resp_iit.id, resp_isb.id]
    prog_ids = [prog_bank.id, prog_gen.id]
    session_keys = [f"user:{uid}" for uid in user_ids]
    s_ids = [
        row.id
        for row in db.query(InteractiveInterviewSession.id)
        .filter(InteractiveInterviewSession.candidate_id.in_(user_ids))
        .all()
    ]
    if s_ids:
        db.query(InterviewSessionTurn).filter(InterviewSessionTurn.session_id.in_(s_ids)).delete(
            synchronize_session=False
        )
        db.query(InteractiveInterviewSession).filter(InteractiveInterviewSession.id.in_(s_ids)).delete(
            synchronize_session=False
        )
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
    q_ids = [
        row.id for row in db.query(InterviewQuestion.id).filter(InterviewQuestion.program_id.in_(prog_ids)).all()
    ]
    if q_ids:
        db.query(InterviewQuestionCriterion).filter(
            InterviewQuestionCriterion.question_id.in_(q_ids)
        ).delete(synchronize_session=False)
        db.query(InterviewQuestion).filter(InterviewQuestion.id.in_(q_ids)).delete(synchronize_session=False)
    db.query(InterviewEvaluationCriterion).filter(
        InterviewEvaluationCriterion.program_id.in_(prog_ids)
    ).delete(synchronize_session=False)
    db.query(ProgramCourse).filter(ProgramCourse.program_id.in_(prog_ids)).delete(synchronize_session=False)
    db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.query(Program).filter(Program.id.in_(prog_ids)).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_iit.id, inst_isb.id])).delete(
        synchronize_session=False
    )
    db.commit()


def test_sa79_bank_selection_progression_and_reference_privacy(client, env79):
    # Auth and eligibility checks.
    assert (
        client.post(
            "/api/interactive-interviews/start",
            json={"application_id": env79["app_a_bank"].id},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/interactive-interviews/start",
            headers=env79["headers_iit"],
            json={"application_id": env79["app_a_bank"].id},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/interactive-interviews/start",
            headers=env79["headers_b"],
            json={"application_id": env79["app_draft"].id},
        ).status_code
        == 409
    )

    # Start BANK_ONLY session requesting 5 questions -> clamps cleanly to the 3 active bank questions.
    start_res = client.post(
        "/api/interactive-interviews/start",
        headers=env79["headers_a"],
        json={
            "application_id": env79["app_a_bank"].id,
            "generation_mode": "BANK_ONLY",
            "total_questions": 5,
            "language": "fr",
        },
    )
    assert start_res.status_code == 200, start_res.text
    d0 = start_res.json()
    sid = d0["session"]["id"]
    assert d0["resumed"] is False
    assert d0["session"]["status"] == "IN_PROGRESS"
    assert d0["session"]["total_questions"] == 3
    assert d0["session"]["current_question_order"] == 1
    assert d0["session"]["answered_questions"] == 0
    assert d0["session"]["interview_slot_id"] == env79["slot"].id

    q1 = d0["current_question"]
    assert q1["question_order"] == 1
    assert q1["difficulty"] == "EASY"
    assert q1["question_source"] == "BANK"
    assert q1["expected_reference_answer"] is None
    assert q1["expected_key_points"] == []

    # Blank answer without skip=True is rejected.
    blank_ans = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "   "},
    )
    assert blank_ans.status_code == 422

    # Answer question 1 -> saves answer and advances to question 2.
    a1 = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "Je souhaite concevoir des architectures distribuées fiables."},
    )
    assert a1.status_code == 200, a1.text
    a1_data = a1.json()
    assert a1_data["completed"] is False
    assert a1_data["saved_turn"]["answer_status"] == "ANSWERED"
    assert a1_data["session"]["answered_questions"] == 1
    assert a1_data["session"]["current_question_order"] == 2
    assert a1_data["next_question"]["difficulty"] == "MEDIUM"
    assert a1_data["next_question"]["bank_question_id"] != q1["bank_question_id"]

    # Calling /start again resumes seamlessly at question 2 without creating another session.
    resumed = client.post(
        "/api/interactive-interviews/start",
        headers=env79["headers_a"],
        json={"application_id": env79["app_a_bank"].id},
    )
    assert resumed.status_code == 200
    assert resumed.json()["resumed"] is True
    assert resumed.json()["session"]["id"] == sid
    assert resumed.json()["current_question"]["question_order"] == 2

    # Candidate can skip question 2 -> advances to question 3 (HARD).
    a2 = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"skip": True},
    )
    assert a2.status_code == 200
    assert a2.json()["saved_turn"]["answer_status"] == "SKIPPED"
    assert a2.json()["next_question"]["question_order"] == 3
    assert a2.json()["next_question"]["difficulty"] == "HARD"

    # Answer question 3 -> completes session.
    a3 = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "J'utilise EXPLAIN ANALYZE pour tracer les requêtes lentes et éviter le code bloquant."},
    )
    assert a3.status_code == 200, a3.text
    a3_data = a3.json()
    assert a3_data["completed"] is True
    assert a3_data["next_question"] is None
    assert a3_data["session"]["status"] == "COMPLETED"
    assert a3_data["session"]["progress_percent"] == 100.0

    # Extra answer after completion is rejected cleanly.
    extra = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "Réponse en trop"},
    )
    assert extra.status_code == 409

    # Candidate detail hides expected answers; Responsable IIT sees them; Responsable ISB gets 403.
    cand_detail = client.get(f"/api/interactive-interviews/{sid}", headers=env79["headers_a"])
    assert cand_detail.status_code == 200
    assert all(t["expected_reference_answer"] is None for t in cand_detail.json()["turns"])

    resp_detail = client.get(f"/api/interactive-interviews/{sid}", headers=env79["headers_iit"])
    assert resp_detail.status_code == 200
    assert resp_detail.json()["turns"][0]["expected_reference_answer"] is not None
    assert len(resp_detail.json()["turns"][0]["expected_key_points"]) >= 1

    assert client.get(f"/api/interactive-interviews/{sid}", headers=env79["headers_isb"]).status_code == 403


def test_sa79_llm_and_adaptive_question_generation_with_fallback(client, env79, monkeypatch):
    calls = {"count": 0}

    class FakeLLM:
        async def generate_chat_reply(self, question, *, language=None, history=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return {
                    "answer": (
                        '{"question_text": "Comment implémenter un parcours en largeur (BFS) sur un graphe ?", '
                        '"topic": "Graphes", "question_type": "TECHNICAL", '
                        '"expected_reference_answer": "Utiliser une file FIFO et un ensemble visited.", '
                        '"expected_key_points": ["File FIFO", "Complexité O(V+E)"]}'
                    )
                }
            raise AppError("Ollama indisponible", status_code=503, code="llm_unavailable")

    monkeypatch.setattr("services.interactive_interview_service.get_llm_service", lambda: FakeLLM())

    # Start LLM_GENERATED session on prog_gen (which has 0 bank questions).
    start = client.post(
        "/api/interactive-interviews/start",
        headers=env79["headers_a"],
        json={
            "application_id": env79["app_a_gen"].id,
            "generation_mode": "LLM_GENERATED",
            "total_questions": 3,
            "use_llm": True,
        },
    )
    assert start.status_code == 200, start.text
    sdata = start.json()
    sid = sdata["session"]["id"]
    q1 = sdata["current_question"]
    assert q1["question_source"] == "LLM"
    assert "BFS" in q1["question_text"]

    # Turn 2: LLM raises 503 -> seamless fallback to ADAPTIVE_TEMPLATE grounded in program/courses.
    r2 = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "Avec une file FIFO pour visiter niveau par niveau.", "use_llm": True},
    )
    assert r2.status_code == 200, r2.text
    q2 = r2.json()["next_question"]
    assert q2["question_source"] == "ADAPTIVE_TEMPLATE"
    assert q2["question_text"] != q1["question_text"]

    # Turn 3: deterministic generation -> distinct Q3, then finish.
    r3 = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "La récursivité nécessite toujours un cas de base.", "use_llm": False},
    )
    assert r3.status_code == 200, r3.text
    q3 = r3.json()["next_question"]
    assert q3["question_text"] not in {q1["question_text"], q2["question_text"]}

    r_done = client.post(
        f"/api/interactive-interviews/{sid}/answer",
        headers=env79["headers_a"],
        json={"answer_text": "Je structure mes tests avant de finaliser."},
    )
    assert r_done.status_code == 200
    assert r_done.json()["completed"] is True


def test_sa79_cancel_session_and_restart_allowed(client, env79):
    s1 = client.post(
        "/api/interactive-interviews/start",
        headers=env79["headers_a"],
        json={"application_id": env79["app_a_bank"].id, "total_questions": 2},
    ).json()["session"]

    cancel_res = client.post(
        f"/api/interactive-interviews/{s1['id']}/cancel",
        headers=env79["headers_a"],
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "CANCELLED"

    # Can start a fresh session once the previous active one was cancelled.
    s2 = client.post(
        "/api/interactive-interviews/start",
        headers=env79["headers_a"],
        json={"application_id": env79["app_a_bank"].id, "total_questions": 2},
    )
    assert s2.status_code == 200
    assert s2.json()["resumed"] is False
    assert s2.json()["session"]["id"] != s1["id"]

    my_list = client.get("/api/interactive-interviews/me", headers=env79["headers_a"])
    assert my_list.status_code == 200
    assert {item["id"] for item in my_list.json()} >= {s1["id"], s2.json()["session"]["id"]}


def test_sa79_agent_interactive_interview_multiturn_pause_resume_and_sa76_coexistence(client, env79):
    # Guest blocked from starting interactive interview.
    guest = client.post(
        "/api/agent/ask",
        json={"query": "Je veux passer l'entretien interactif", "session_id": f"g79-{uuid4().hex[:6]}"},
    )
    assert guest.status_code == 200
    assert guest.json()["refused"] is True
    assert guest.json()["tool_calls"][0]["tool_name"] == "interactive_interview"
    assert guest.json()["tool_calls"][0]["status"] == "blocked"

    headers = env79["headers_a"]

    # Booking intent (SA-76) still routes cleanly to book_interview, not interactive_interview.
    booking_check = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Je veux réserver un entretien"},
    )
    assert booking_check.status_code == 200
    assert booking_check.json()["intent"] == "book_interview"

    # Start interactive interview via agent -> multiple apps -> asks which one.
    ask1 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Je veux passer l'entretien interactif"},
    )
    assert ask1.status_code == 200, ask1.text
    d1 = ask1.json()
    assert d1["intent"] == "interactive_interview"
    assert d1["needs_clarification"] is True
    assert "application_id" in d1["missing_profile_fields"]

    # Choose app_a_bank -> agent launches interview and poses Question 1.
    ask2 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": f"Pour mon dossier {env79['app_a_bank'].application_number}"},
    )
    assert ask2.status_code == 200, ask2.text
    d2 = ask2.json()
    assert d2["intent"] == "interactive_interview"
    assert d2["interview_session"] is not None
    assert d2["workflow_summary"]["current_question_order"] == 1
    assert "Question 1/" in d2["answer"]
    sid = d2["workflow_summary"]["session_id"]

    # Candidate gives an answer mentioning 'programme' and 'licence' -> MUST stay inside interview!
    ask3 = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Ce programme complète ma licence avec une spécialisation en génie logiciel."},
    )
    assert ask3.status_code == 200, ask3.text
    d3 = ask3.json()
    assert d3["intent"] == "interactive_interview"
    assert d3["workflow_summary"]["answered_questions"] == 1
    assert d3["workflow_summary"]["current_question_order"] == 2
    assert "Question 2/" in d3["answer"]

    # Pause mid-interview -> ask catalog question -> resume right at Question 2.
    pause = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Arrêter l'entretien pour le moment"},
    )
    assert pause.status_code == 200
    assert "pause" in pause.json()["answer"].lower()

    unrelated = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Quels sont les programmes disponibles ?"},
    )
    assert unrelated.status_code == 200
    assert unrelated.json()["intent"] == "catalog_programs"

    resume = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Reprendre mon entretien interactif"},
    )
    assert resume.status_code == 200, resume.text
    rjson = resume.json()
    assert rjson["intent"] == "interactive_interview"
    assert rjson["workflow_summary"]["session_id"] == sid
    assert rjson["workflow_summary"]["answered_questions"] == 1
    assert rjson["workflow_summary"]["current_question_order"] == 2
    assert "Question 2/" in rjson["answer"]
