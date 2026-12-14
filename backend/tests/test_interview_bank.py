"""API and service tests for the interview question bank and grading criteria (SA-78)."""

from uuid import uuid4

import pytest

from models.catalog import Institution, Program
from models.interview_bank import (
    InterviewEvaluationCriterion,
    InterviewQuestion,
    InterviewQuestionCriterion,
)
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env78(db):
    tag = uuid4().hex[:4].upper()
    inst_iit = Institution(code=f"II{tag}", name_fr="IIT Test SA78")
    inst_isb = Institution(code=f"IB{tag}", name_fr="ISB Test SA78")
    db.add_all([inst_iit, inst_isb])
    db.flush()

    prog_iit = Program(
        institution_id=inst_iit.id,
        code=f"ING78{tag}",
        name_fr="Cycle Ingénieur GLID",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    prog_isb = Program(
        institution_id=inst_isb.id,
        code=f"LIC78{tag}",
        name_fr="Licence Business Analytics",
        track="LICENCE",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand = User(
        email=f"cand78-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Salma",
        last_name="Ben Ali",
        institution_id=None,
    )
    resp_iit = User(
        email=f"resp78-iit-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Karim",
        last_name="Trabelsi",
        institution_id=inst_iit.id,
    )
    resp_isb = User(
        email=f"resp78-isb-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Sonia",
        last_name="Triki",
        institution_id=inst_isb.id,
    )
    admin = User(
        email=f"admin78-{tag.lower()}@test.tn",
        password_hash=hash_password("secret123"),
        role="ADMINISTRATEUR",
        first_name="Super",
        last_name="Admin",
        institution_id=None,
    )
    db.add_all([prog_iit, prog_isb, cand, resp_iit, resp_isb, admin])
    db.commit()

    yield {
        "inst_iit": inst_iit,
        "inst_isb": inst_isb,
        "prog_iit": prog_iit,
        "prog_isb": prog_isb,
        "headers_cand": {"Authorization": f"Bearer {create_access_token(cand.id, cand.role)}"},
        "headers_iit": {"Authorization": f"Bearer {create_access_token(resp_iit.id, resp_iit.role)}"},
        "headers_isb": {"Authorization": f"Bearer {create_access_token(resp_isb.id, resp_isb.role)}"},
        "headers_admin": {"Authorization": f"Bearer {create_access_token(admin.id, admin.role)}"},
    }

    prog_ids = [prog_iit.id, prog_isb.id]
    q_ids = [
        row.id
        for row in db.query(InterviewQuestion.id)
        .filter(InterviewQuestion.program_id.in_(prog_ids))
        .all()
    ]
    if q_ids:
        db.query(InterviewQuestionCriterion).filter(
            InterviewQuestionCriterion.question_id.in_(q_ids)
        ).delete(synchronize_session=False)
        db.query(InterviewQuestion).filter(InterviewQuestion.id.in_(q_ids)).delete(
            synchronize_session=False
        )
    db.query(InterviewEvaluationCriterion).filter(
        InterviewEvaluationCriterion.program_id.in_(prog_ids)
    ).delete(synchronize_session=False)
    db.query(User).filter(User.id.in_([cand.id, resp_iit.id, resp_isb.id, admin.id])).delete(
        synchronize_session=False
    )
    db.query(Program).filter(Program.id.in_(prog_ids)).delete(synchronize_session=False)
    db.query(Institution).filter(Institution.id.in_([inst_iit.id, inst_isb.id])).delete(
        synchronize_session=False
    )
    db.commit()


def test_sa78_rbac_and_institution_scoping(client, env78):
    pid = env78["prog_iit"].id

    # Anonymous and CANDIDAT are strictly blocked from viewing reference answers or criteria bank.
    assert client.get(f"/api/interview-bank/programs/{pid}/questions").status_code == 401
    assert client.get(f"/api/interview-bank/programs/{pid}/criteria").status_code == 401
    assert (
        client.get(f"/api/interview-bank/programs/{pid}/questions", headers=env78["headers_cand"]).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/interview-bank/programs/{pid}/criteria",
            headers=env78["headers_cand"],
            json={"name": "Motivation", "max_score": 5.0},
        ).status_code
        == 403
    )

    # Cross-institution RESPONSABLE is blocked.
    cross = client.post(
        f"/api/interview-bank/programs/{pid}/criteria",
        headers=env78["headers_isb"],
        json={"name": "Technique", "max_score": 10.0},
    )
    assert cross.status_code == 403
    assert cross.json()["error"]["code"] == "forbidden_institution"

    # ADMINISTRATEUR can access any program.
    summary_admin = client.get(
        f"/api/interview-bank/programs/{pid}/summary",
        headers=env78["headers_admin"],
    )
    assert summary_admin.status_code == 200
    assert summary_admin.json()["is_ready_for_interview"] is False


def test_sa78_criteria_crud_rubric_validation_and_code_uniqueness(client, env78):
    pid_iit = env78["prog_iit"].id
    pid_isb = env78["prog_isb"].id

    # Create criterion with rubric_levels using 'level' alias.
    c1 = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={
            "code": " tech ",
            "name": "Maîtrise technique",
            "description": "Justesse des concepts algorithmiques et bases de données.",
            "max_score": 10.0,
            "weight": 2.0,
            "display_order": 1,
            "rubric_levels": [
                {"level": "Insuffisant", "min_score": 0, "max_score": 4, "description": "Erreurs majeures"},
                {"label": "Satisfaisant", "min_score": 4.5, "max_score": 10, "description": "Réponse structurée"},
            ],
        },
    )
    assert c1.status_code == 201, c1.text
    d1 = c1.json()
    assert d1["code"] == "TECH"
    assert d1["rubric_levels"][0]["label"] == "Insuffisant"

    # Duplicate code in the same program rejected with 409.
    dup = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "TECH", "name": "Autre critère"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "criterion_code_exists"

    # Same code in another program is allowed.
    other_prog = client.post(
        f"/api/interview-bank/programs/{pid_isb}/criteria",
        headers=env78["headers_isb"],
        json={"code": "TECH", "name": "Analytique Business", "max_score": 5.0},
    )
    assert other_prog.status_code == 201

    # Rubric max > criterion max_score rejected on creation (422) and update (400).
    bad_rubric = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={
            "name": "Communication",
            "max_score": 5.0,
            "rubric_levels": [{"label": "Haut", "min_score": 0, "max_score": 8.0}],
        },
    )
    assert bad_rubric.status_code == 422

    bad_patch_max = client.patch(
        f"/api/interview-bank/criteria/{d1['id']}",
        headers=env78["headers_iit"],
        json={"max_score": 6.0},  # existing rubric_levels reaches 10.0
    )
    assert bad_patch_max.status_code == 400
    assert bad_patch_max.json()["error"]["code"] == "invalid_rubric_range"

    # Deactivate and filter active_only.
    c2 = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "ARCH", "name": "Critère archivé", "is_active": False},
    ).json()
    active_list = client.get(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
    ).json()
    all_list = client.get(
        f"/api/interview-bank/programs/{pid_iit}/criteria?active_only=false",
        headers=env78["headers_iit"],
    ).json()
    assert [c["id"] for c in active_list] == [d1["id"]]
    assert {c["id"] for c in all_list} == {d1["id"], c2["id"]}


def test_sa78_questions_crud_aliases_filtering_and_criterion_linking(client, env78):
    pid_iit = env78["prog_iit"].id
    pid_isb = env78["prog_isb"].id

    crit_tech = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "TECH", "name": "Rigueur technique", "max_score": 10.0, "weight": 2.0},
    ).json()
    crit_motiv = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "MOTIV", "name": "Motivation et projet", "max_score": 5.0, "weight": 1.0},
    ).json()
    crit_inactive = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "OLD", "name": "Ancien critère", "is_active": False},
    ).json()
    crit_isb = client.post(
        f"/api/interview-bank/programs/{pid_isb}/criteria",
        headers=env78["headers_isb"],
        json={"code": "BIZ", "name": "Vision métier", "max_score": 10.0},
    ).json()

    # Cross-program criterion link must be rejected.
    cross_link = client.post(
        f"/api/interview-bank/programs/{pid_iit}/questions",
        headers=env78["headers_iit"],
        json={
            "question_text": "Expliquez le principe de normalisation SQL (1NF à 3NF).",
            "reference_answer": "La normalisation élimine les redondances et dépendances transitives.",
            "difficulty": "facile",
            "criterion_ids": [crit_isb["id"]],
        },
    )
    assert cross_link.status_code == 400
    assert cross_link.json()["error"]["code"] == "criterion_program_mismatch"

    # Inactive criterion link rejected.
    inactive_link = client.post(
        f"/api/interview-bank/programs/{pid_iit}/questions",
        headers=env78["headers_iit"],
        json={
            "question_text": "Quelle est la différence entre TCP et UDP ?",
            "reference_answer": "TCP est orienté connexion avec contrôle, UDP est sans connexion.",
            "criterion_ids": [crit_inactive["id"]],
        },
    )
    assert inactive_link.status_code == 400
    assert inactive_link.json()["error"]["code"] == "criterion_inactive"

    # Create valid question with French aliases, key points deduplication, and criterion weights.
    q1 = client.post(
        f"/api/interview-bank/programs/{pid_iit}/questions",
        headers=env78["headers_iit"],
        json={
            "topic": "Bases de données",
            "question_text": "Un étudiant constate une requête SQL lente sur 5 millions de lignes : que vérifiez-vous ?",
            "reference_answer": "Analyser le plan d'exécution (EXPLAIN ANALYZE), vérifier les index B-Tree et éviter les scans séquentiels inutiles.",
            "key_points": ["EXPLAIN ANALYZE", "Indexation", "explain analyze", "Jointures / filtres"],
            "difficulty": "difficile",
            "question_type": "étude de cas",
            "language": "français",
            "max_score": 10.0,
            "expected_duration_minutes": 6,
            "evaluation_rubric": "Accorder 4 pts sur EXPLAIN, 4 pts sur les index, 2 pts sur la clarté.",
            "tags": ["SQL", "PostgreSQL", "sql"],
            "criterion_links": [
                {"criterion_id": crit_tech["id"], "weight": 2.0, "notes": "Attendu précis sur les index"},
                {"criterion_id": crit_motiv["id"], "weight": 0.5},
            ],
        },
    )
    assert q1.status_code == 201, q1.text
    q1_data = q1.json()
    assert q1_data["difficulty"] == "HARD"
    assert q1_data["difficulty_label"] == "Difficile"
    assert q1_data["question_type"] == "CASE_STUDY"
    assert q1_data["question_type_label"] == "Étude de cas"
    assert q1_data["language"] == "FR"
    assert q1_data["key_points"] == ["EXPLAIN ANALYZE", "Indexation", "Jointures / filtres"]
    assert q1_data["tags"] == ["SQL", "PostgreSQL"]
    assert len(q1_data["criteria"]) == 2
    assert q1_data["criteria"][0]["criterion_code"] == "TECH"

    # Second question with shortcut criterion_ids.
    q2 = client.post(
        f"/api/interview-bank/programs/{pid_iit}/questions",
        headers=env78["headers_iit"],
        json={
            "topic": "Motivation",
            "question_text": "Pourquoi souhaitez-vous intégrer le cycle ingénieur GLID à l'IIT ?",
            "reference_answer": "Cohérence avec le projet professionnel, intérêt pour le génie logiciel et l'IA.",
            "difficulty": "facile",
            "question_type": "motivation",
            "criterion_ids": [crit_motiv["id"]],
        },
    )
    assert q2.status_code == 201, q2.text
    q2_data = q2.json()
    assert q2_data["difficulty"] == "EASY"
    assert q2_data["question_type"] == "MOTIVATION"

    # Filter questions by difficulty, type, and topic.
    hard_only = client.get(
        f"/api/interview-bank/programs/{pid_iit}/questions?difficulty=difficile",
        headers=env78["headers_iit"],
    ).json()
    assert [q["id"] for q in hard_only] == [q1_data["id"]]

    bad_filter = client.get(
        f"/api/interview-bank/programs/{pid_iit}/questions?difficulty=impossible",
        headers=env78["headers_iit"],
    )
    assert bad_filter.status_code == 400
    assert bad_filter.json()["error"]["code"] == "invalid_difficulty"

    # Patch q1 keeping same criterion with updated weight (tests flush before re-insert), then verify detail.
    patched = client.patch(
        f"/api/interview-bank/questions/{q1_data['id']}",
        headers=env78["headers_iit"],
        json={
            "difficulty": "moyen",
            "criterion_links": [{"criterion_id": crit_tech["id"], "weight": 3.0}],
        },
    )
    assert patched.status_code == 200, patched.text
    pdata = patched.json()
    assert pdata["difficulty"] == "MEDIUM"
    assert len(pdata["criteria"]) == 1
    assert pdata["criteria"][0]["weight"] == 3.0

    detail = client.get(
        f"/api/interview-bank/questions/{q1_data['id']}",
        headers=env78["headers_iit"],
    )
    assert detail.status_code == 200
    assert detail.json()["reference_answer"].startswith("Analyser le plan")


def test_sa78_bank_summary_and_delete_lifecycle(client, env78):
    pid_iit = env78["prog_iit"].id

    c_tech = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "TECH", "name": "Technique", "max_score": 12.0, "weight": 2.0},
    ).json()
    c_comm = client.post(
        f"/api/interview-bank/programs/{pid_iit}/criteria",
        headers=env78["headers_iit"],
        json={"code": "COMM", "name": "Communication", "max_score": 8.0, "weight": 1.0},
    ).json()

    q = client.post(
        f"/api/interview-bank/programs/{pid_iit}/questions",
        headers=env78["headers_iit"],
        json={
            "topic": "Algorithmique",
            "question_text": "Quelle est la complexité temporelle moyenne du tri rapide (Quicksort) ?",
            "reference_answer": "O(n log n) en moyenne, O(n^2) au pire cas sans choix adapté du pivot.",
            "difficulty": "MEDIUM",
            "question_type": "TECHNICAL",
            "criterion_ids": [c_tech["id"], c_comm["id"]],
        },
    ).json()

    summary = client.get(
        f"/api/interview-bank/programs/{pid_iit}/summary",
        headers=env78["headers_iit"],
    )
    assert summary.status_code == 200, summary.text
    sdata = summary.json()
    assert sdata["program_code"] == env78["prog_iit"].code
    assert sdata["institution_code"] == env78["inst_iit"].code
    assert sdata["active_criteria"] == 2
    assert sdata["total_criteria_weight"] == 3.0
    assert sdata["total_criteria_max_score"] == 20.0
    assert sdata["active_questions"] == 1
    assert sdata["by_difficulty"]["MEDIUM"] == 1
    assert sdata["by_type"]["TECHNICAL"] == 1
    assert sdata["topics"] == ["Algorithmique"]
    assert sdata["is_ready_for_interview"] is True

    # Deleting criterion c_comm cascades its link cleanly without deleting the question.
    del_c = client.delete(
        f"/api/interview-bank/criteria/{c_comm['id']}",
        headers=env78["headers_iit"],
    )
    assert del_c.status_code == 200
    assert del_c.json()["deleted_criterion_id"] == c_comm["id"]

    q_after_c_del = client.get(
        f"/api/interview-bank/questions/{q['id']}",
        headers=env78["headers_iit"],
    ).json()
    assert [c["criterion_id"] for c in q_after_c_del["criteria"]] == [c_tech["id"]]

    # Deleting the question leaves summary with active_questions=0 -> not ready.
    del_q = client.delete(
        f"/api/interview-bank/questions/{q['id']}",
        headers=env78["headers_iit"],
    )
    assert del_q.status_code == 200
    assert del_q.json()["deleted_question_id"] == q["id"]

    summary_after = client.get(
        f"/api/interview-bank/programs/{pid_iit}/summary",
        headers=env78["headers_iit"],
    ).json()
    assert summary_after["active_questions"] == 0
    assert summary_after["is_ready_for_interview"] is False
