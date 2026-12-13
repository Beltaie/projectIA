"""API and evaluation engine tests for SA-80 (answer assessment, unreliable flags, and report review)."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from core.errors import AppError
from models.application import Application
from models.catalog import Institution, Program
from models.interview_bank import (
    InterviewEvaluationCriterion,
    InterviewQuestion,
    InterviewQuestionCriterion,
)
from models.interview_evaluation import InterviewEvaluationReport
from models.interview_session import InteractiveInterviewSession, InterviewSessionTurn
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env80(db):
    tag = uuid4().hex[:4].upper()
    inst_iit = Institution(code=f"I80{tag}", name_fr="IIT Sfax SA80")
    inst_isb = Institution(code=f"B80{tag}", name_fr="ISB Sfax SA80")
    db.add_all([inst_iit, inst_isb])
    db.flush()

    prog = Program(
        institution_id=inst_iit.id,
        code=f"ING80{tag}",
        name_fr="Cycle Ingénieur Génie Logiciel",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand80a-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Amine",
        last_name="Ben Salah",
        phone="+21622000801",
        institution_id=None,
    )
    cand_b = User(
        email=f"cand80b-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Nour",
        last_name="Gharbi",
        phone="+21622000802",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp80-iit-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst_iit.id,
    )
    resp_isb = User(
        email=f"resp80-isb-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Sonia",
        last_name="Triki",
        institution_id=inst_isb.id,
    )
    db.add_all([prog, cand_a, cand_b, resp_iit, resp_isb])
    db.flush()

    crit_motiv = InterviewEvaluationCriterion(
        program_id=prog.id,
        code="MOTIV",
        name="Motivation et projet professionnel",
        max_score=5.0,
        weight=1.0,
        display_order=1,
        rubric_levels=[
            {"label": "À renforcer", "min_score": 0, "max_score": 2.4},
            {"label": "Solide", "min_score": 2.5, "max_score": 5.0},
        ],
        is_active=True,
    )
    crit_tech = InterviewEvaluationCriterion(
        program_id=prog.id,
        code="TECH",
        name="Maîtrise technique",
        max_score=10.0,
        weight=2.0,
        display_order=2,
        rubric_levels=[
            {"label": "Insuffisant", "min_score": 0, "max_score": 4.4},
            {"label": "Satisfaisant", "min_score": 4.5, "max_score": 7.9},
            {"label": "Excellent", "min_score": 8.0, "max_score": 10.0},
        ],
        is_active=True,
    )
    db.add_all([crit_motiv, crit_tech])
    db.flush()

    q_motiv = InterviewQuestion(
        program_id=prog.id,
        topic="Motivation",
        question_text="Pourquoi souhaitez-vous rejoindre le cycle ingénieur génie logiciel ?",
        reference_answer="Intérêt pour l'architecture logicielle et un projet professionnel structuré.",
        key_points=["Architecture logicielle", "Projet professionnel"],
        difficulty="EASY",
        question_type="MOTIVATION",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    q_sql = InterviewQuestion(
        program_id=prog.id,
        topic="Bases de données",
        question_text="Quel est l'intérêt et le compromis d'un index B-Tree en SQL ?",
        reference_answer="L'index B-Tree accélère les recherches SELECT mais ajoute un coût lors des écritures.",
        key_points=["Accélération SELECT", "Compromis écriture"],
        difficulty="MEDIUM",
        question_type="TECHNICAL",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    q_api = InterviewQuestion(
        program_id=prog.id,
        topic="Architecture API",
        question_text="Comment optimiser un endpoint FastAPI lent ?",
        reference_answer="Profiler les requêtes SQL et éviter les opérations bloquantes dans la boucle asyncio.",
        key_points=["Requêtes SQL", "Asynchrone non bloquant"],
        difficulty="MEDIUM",
        question_type="TECHNICAL",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    q_sec = InterviewQuestion(
        program_id=prog.id,
        topic="Sécurité Web",
        question_text="Comment protéger une API REST contre les accès non autorisés ?",
        reference_answer="Vérifier l'authentification JWT, le RBAC par rôle et isoler les ressources par propriétaire.",
        key_points=["JWT authentification", "Contrôle RBAC"],
        difficulty="HARD",
        question_type="CASE_STUDY",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    q_algo = InterviewQuestion(
        program_id=prog.id,
        topic="Algorithmique",
        question_text="Quelle est la différence entre BFS et DFS sur un graphe ?",
        reference_answer="BFS parcourt en largeur avec une file FIFO, DFS en profondeur avec une pile ou récursivité.",
        key_points=["File FIFO", "Parcours largeur profondeur"],
        difficulty="HARD",
        question_type="TECHNICAL",
        language="FR",
        max_score=10.0,
        is_active=True,
    )
    db.add_all([q_motiv, q_sql, q_api, q_sec, q_algo])
    db.flush()

    db.add_all(
        [
            InterviewQuestionCriterion(question_id=q_motiv.id, criterion_id=crit_motiv.id, weight=1.0),
            InterviewQuestionCriterion(question_id=q_sql.id, criterion_id=crit_tech.id, weight=1.5),
            InterviewQuestionCriterion(question_id=q_api.id, criterion_id=crit_tech.id, weight=1.0),
            InterviewQuestionCriterion(question_id=q_sec.id, criterion_id=crit_tech.id, weight=1.0),
            InterviewQuestionCriterion(question_id=q_algo.id, criterion_id=crit_tech.id, weight=1.0),
        ]
    )

    app_a = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_a.id,
        program_id=prog.id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    app_b = Application(
        application_number=f"APP-2026-{uuid4().hex[:6].upper()}",
        candidate_id=cand_b.id,
        program_id=prog.id,
        academic_year="2026/2027",
        status="SUBMITTED",
        submitted_at=datetime.now(timezone.utc),
    )
    db.add_all([app_a, app_b])
    db.commit()

    yield {
        "prog": prog,
        "crit_motiv": crit_motiv,
        "crit_tech": crit_tech,
        "questions": [q_motiv, q_sql, q_api, q_sec, q_algo],
        "app_a": app_a,
        "app_b": app_b,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
        "headers_iit": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
        "headers_isb": {"Authorization": f"Bearer {create_access_token(resp_isb.id, resp_isb.role)}"},
    }

    user_ids = [cand_a.id, cand_b.id, resp_iit.id, resp_isb.id]
    s_ids = [
        row.id
        for row in db.query(InteractiveInterviewSession.id)
        .filter(InteractiveInterviewSession.candidate_id.in_(user_ids))
        .all()
    ]
    if s_ids:
        db.query(InterviewEvaluationReport).filter(
            InterviewEvaluationReport.session_id.in_(s_ids)
        ).delete(synchronize_session=False)
        db.query(InterviewSessionTurn).filter(InterviewSessionTurn.session_id.in_(s_ids)).delete(
            synchronize_session=False
        )
        db.query(InteractiveInterviewSession).filter(InteractiveInterviewSession.id.in_(s_ids)).delete(
            synchronize_session=False
        )
    db.query(Application).filter(Application.candidate_id.in_(user_ids)).delete(synchronize_session=False)
    q_ids = [row.id for row in db.query(InterviewQuestion.id).filter_by(program_id=prog.id).all()]
    if q_ids:
        db.query(InterviewQuestionCriterion).filter(
            InterviewQuestionCriterion.question_id.in_(q_ids)
        ).delete(synchronize_session=False)
        db.query(InterviewQuestion).filter(InterviewQuestion.id.in_(q_ids)).delete(synchronize_session=False)
    db.query(InterviewEvaluationCriterion).filter_by(program_id=prog.id).delete(synchronize_session=False)
    db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.query(Program).filter_by(id=prog.id).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_iit.id, inst_isb.id])).delete(
        synchronize_session=False
    )
    db.commit()


def test_sa80_evaluate_criteria_synthesis_and_unreliable_alerts(client, env80):
    # Start 5-question BANK_ONLY interview for Candidate A.
    start = client.post(
        "/api/interactive-interviews/start",
        headers=env80["headers_a"],
        json={"application_id": env80["app_a"].id, "generation_mode": "BANK_ONLY", "total_questions": 5},
    )
    assert start.status_code == 200, start.text
    sid = start.json()["session"]["id"]

    # Evaluating before COMPLETED must fail with 409.
    early = client.post(f"/api/interactive-interviews/{sid}/evaluate", headers=env80["headers_iit"])
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "interview_session_not_completed"

    # Provide answers dynamically tailored to the exact question topic asked at each step.
    topic_answers = {
        "Motivation": {
            "answer_text": (
                "J'ai un projet professionnel solide axé sur l'architecture logicielle et les systèmes distribués."
            )
        },
        "Bases de données": {
            "answer_text": (
                "L'index B-Tree permet une forte accélération SELECT sur les recherches, avec un compromis en écriture lors des insertions."
            )
        },
        "Architecture API": {"answer_text": "Je ne sais pas"},
        "Sécurité Web": {"answer_text": "Aujourd'hui il fait beau à Sfax et j'aime voyager en été."},
        "Algorithmique": {"skip": True},
    }

    current_q = start.json()["current_question"]
    for _ in range(5):
        payload = topic_answers[current_q["topic"]]
        ans = client.post(
            f"/api/interactive-interviews/{sid}/answer",
            headers=env80["headers_a"],
            json=payload,
        )
        assert ans.status_code == 200, ans.text
        current_q = ans.json()["next_question"]

    # Generate evaluation report as Responsable IIT.
    eval_res = client.post(
        f"/api/interactive-interviews/{sid}/evaluate",
        headers=env80["headers_iit"],
        json={"use_llm": False},
    )
    assert eval_res.status_code == 200, eval_res.text
    report = eval_res.json()

    assert report["evaluation_method"] == "DETERMINISTIC"
    assert report["status"] == "GENERATED"
    assert report["total_turns_count"] == 5
    assert report["reliable_turns_count"] == 2
    assert report["unreliable_turns_count"] == 3
    assert report["reliability_rate_percent"] == 40.0
    assert report["requires_human_review"] is True

    # Evaluable score reflects only the 2 well-answered questions; overall score averages over all 5.
    assert report["evaluable_score_percent"] > 75.0
    assert report["overall_score_percent"] < report["evaluable_score_percent"]

    # Check unreliable reasons explicitly flagged for the 3 unassessable answers.
    reasons_found = {r for item in report["unreliable_turns"] for r in item["unreliable_reasons"]}
    assert reasons_found == {
        "insufficient_or_non_informative",
        "off_topic_or_unverifiable",
        "skipped",
    }

    # Both program criteria received scores grounded in the evaluable answers + rubric labels.
    by_code = {c["code"]: c for c in report["criterion_scores"]}
    assert by_code["MOTIV"]["attribution"] == "direct_link"
    assert by_code["MOTIV"]["rubric_level_label"] == "Solide"
    assert by_code["TECH"]["unreliable_turns_count"] == 3
    assert by_code["TECH"]["evaluated_turns_count"] == 1
    assert report["strengths"]
    assert report["weaknesses"]
    assert "n'ont pas pu être évaluées de façon fiable" in report["summary_text"]

    # Privacy & scoping checks on report retrieval.
    assert client.get(f"/api/interactive-interviews/{sid}/report", headers=env80["headers_b"]).status_code == 403
    assert client.get(f"/api/interactive-interviews/{sid}/report", headers=env80["headers_isb"]).status_code == 403

    cand_report = client.get(f"/api/interactive-interviews/{sid}/report", headers=env80["headers_a"])
    assert cand_report.status_code == 200
    assert all(t["matched_key_points"] == [] and t["missing_key_points"] == [] for t in cand_report.json()["turn_evaluations"])


def test_sa80_all_unreliable_answers_yields_insufficient_data_without_hallucination(client, env80):
    start = client.post(
        "/api/interactive-interviews/start",
        headers=env80["headers_b"],
        json={"application_id": env80["app_b"].id, "generation_mode": "BANK_ONLY", "total_questions": 2},
    ).json()
    sid = start["session"]["id"]

    client.post(f"/api/interactive-interviews/{sid}/answer", headers=env80["headers_b"], json={"answer_text": "nsp"})
    client.post(f"/api/interactive-interviews/{sid}/answer", headers=env80["headers_b"], json={"skip": True})

    res = client.post(f"/api/interactive-interviews/{sid}/evaluate", headers=env80["headers_b"])
    assert res.status_code == 200, res.text
    report = res.json()
    assert report["estimated_level"] == "INSUFFICIENT_DATA"
    assert report["overall_score_percent"] is None
    assert report["evaluable_score_percent"] is None
    assert report["reliability_rate_percent"] == 0.0
    assert report["unreliable_turns_count"] == 2
    assert report["requires_human_review"] is True


def test_sa80_hybrid_llm_evaluation_fallback_and_human_review_workflow(client, env80, monkeypatch):
    # Complete a 2-question interview cleanly.
    start = client.post(
        "/api/interactive-interviews/start",
        headers=env80["headers_a"],
        json={"application_id": env80["app_a"].id, "generation_mode": "BANK_ONLY", "total_questions": 2},
    ).json()
    sid = start["session"]["id"]

    topic_answers = {
        "Motivation": "Mon projet professionnel vise l'architecture logicielle et les microservices.",
        "Bases de données": "Un index B-Tree accélère SELECT mais coûte en écriture sur les tables fréquemment modifiées.",
        "Architecture API": "Il faut profiler les requêtes SQL et éviter tout appel synchrone bloquant.",
        "Sécurité Web": "Il faut vérifier l'authentification JWT et appliquer un contrôle RBAC strict.",
        "Algorithmique": "BFS effectue un parcours en largeur avec une file FIFO, tandis que DFS explore en profondeur.",
    }
    current_q = start["current_question"]
    for _ in range(2):
        ans_res = client.post(
            f"/api/interactive-interviews/{sid}/answer",
            headers=env80["headers_a"],
            json={"answer_text": topic_answers[current_q["topic"]]},
        )
        assert ans_res.status_code == 200, ans_res.text
        current_q = ans_res.json()["next_question"]

    call_idx = {"n": 0}

    class MockEvaluatorLLM:
        async def generate_chat_reply(self, prompt, *, language=None, history=None):
            call_idx["n"] += 1
            if call_idx["n"] == 1:
                return {
                    "answer": (
                        '{"evaluable": true, "unreliable_reason": null, "score_ratio": 0.9, '
                        '"matched_key_points": ["Architecture logicielle", "Projet professionnel"], '
                        '"missing_key_points": [], "comment": "Réponse cohérente et motivée."}'
                    )
                }
            if call_idx["n"] == 2:
                return {
                    "answer": (
                        '{"evaluable": false, "unreliable_reason": "Réponse ambiguë nécessitant un examen oral.", '
                        '"score_ratio": 0.0, "matched_key_points": [], "missing_key_points": [], "comment": ""}'
                    )
                }
            raise AppError("Ollama hors ligne", status_code=503, code="llm_unavailable")

    monkeypatch.setattr("services.interview_evaluation_service.get_llm_service", lambda: MockEvaluatorLLM())

    # 1. Hybrid evaluation respects LLM unreliable flag on Q2.
    hybrid = client.post(
        f"/api/interactive-interviews/{sid}/evaluate",
        headers=env80["headers_iit"],
        json={"use_llm": True},
    )
    assert hybrid.status_code == 200, hybrid.text
    hdata = hybrid.json()
    assert hdata["evaluation_method"] == "HYBRID"
    assert hdata["reliable_turns_count"] == 1
    assert hdata["unreliable_turns_count"] == 1
    assert hdata["unreliable_turns"][0]["unreliable_reasons"] == ["llm_marked_unreliable"]

    # 2. Recompute when Ollama is offline -> falls back safely to DETERMINISTIC with explicit warning.
    recomputed = client.post(
        f"/api/interactive-interviews/{sid}/evaluate",
        headers=env80["headers_iit"],
        json={"use_llm": True, "force_recompute": True},
    )
    assert recomputed.status_code == 200, recomputed.text
    rdata = recomputed.json()
    assert rdata["evaluation_method"] == "DETERMINISTIC"
    assert rdata["reliable_turns_count"] == 2
    assert any("Ollama" in w for w in rdata["warnings"])

    # 3. Only Responsable (own institution) / Admin can validate the report.
    assert (
        client.post(
            f"/api/interactive-interviews/{sid}/report/review",
            headers=env80["headers_a"],
            json={"status": "VALIDATED"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/interactive-interviews/{sid}/report/review",
            headers=env80["headers_isb"],
            json={"status": "VALIDATED"},
        ).status_code
        == 403
    )

    reviewed = client.post(
        f"/api/interactive-interviews/{sid}/report/review",
        headers=env80["headers_iit"],
        json={"status": "VALIDATED", "reviewer_comment": "Candidat validé pour le cycle ingénieur."},
    )
    assert reviewed.status_code == 200, reviewed.text
    rev_data = reviewed.json()
    assert rev_data["status"] == "VALIDATED"
    assert rev_data["requires_human_review"] is False
    assert rev_data["reviewed_at"] is not None

    # 4. Manager listing shows IIT report to IIT manager and hides it from ISB manager.
    iit_reports = client.get("/api/interactive-interviews/reports", headers=env80["headers_iit"]).json()
    isb_reports = client.get("/api/interactive-interviews/reports", headers=env80["headers_isb"]).json()
    assert any(r["session_id"] == sid and r["status"] == "VALIDATED" for r in iit_reports)
    assert not any(r["session_id"] == sid for r in isb_reports)
