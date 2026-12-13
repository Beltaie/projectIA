"""Tests for course comparison and correspondence calculation (SA-71)."""

from uuid import uuid4

import pytest

from models.catalog import Institution, Program, ProgramCourse
from models.equivalence import EquivalenceCourse, EquivalenceDossier
from models.user import User
from services.auth_service import create_access_token, hash_password


@pytest.fixture
def env(db):
    inst = Institution(code=f"E71{uuid4().hex[:4].upper()}", name_fr="IIT Sfax")
    db.add(inst)
    db.flush()

    ing_prog = Program(
        institution_id=inst.id,
        code=f"ING-IA-{uuid4().hex[:4].upper()}",
        name_fr="Cycle Ingénieur Intelligence Artificielle",
        track="INGENIEUR",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    licence_prog = Program(
        institution_id=inst.id,
        code=f"LIC-INFO-{uuid4().hex[:4].upper()}",
        name_fr="Licence Informatique",
        track="LICENCE",
        duration_years=3,
        language_of_instruction="FR",
        is_active=True,
    )
    cand_a = User(
        email=f"cand71a-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Yassine",
        last_name="Ben Salah",
        institution_id=None,
    )
    cand_b = User(
        email=f"cand71b-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Nour",
        last_name="Gharbi",
        institution_id=None,
    )
    db.add_all([ing_prog, licence_prog, cand_a, cand_b])
    db.flush()

    official_courses = [
        ProgramCourse(
            program_id=ing_prog.id,
            code="ING-ALGO-1",
            title="Algorithmique avancée",
            semester="S1",
            credits=6.0,
            hours_total=42.0,
            description="Structures de données, arbres, graphes, complexité algorithmique.",
            competencies=["Complexité algorithmique", "Algorithmes sur graphes"],
            is_required=True,
        ),
        ProgramCourse(
            program_id=ing_prog.id,
            code="ING-BDD-1",
            title="Bases de données relationnelles",
            semester="S1",
            credits=6.0,
            hours_total=40.0,
            description="Modèle relationnel, SQL avancé, normalisation, transactions.",
            competencies=["SQL avancé", "Normalisation relationnelle"],
            is_required=True,
        ),
        ProgramCourse(
            program_id=ing_prog.id,
            code="ING-CLOUD-1",
            title="Architecture Cloud et Kubernetes",
            semester="S2",
            credits=4.0,
            hours_total=30.0,
            description="Conteneurisation, orchestration, microservices distribués.",
            competencies=["Déploiement conteneurs", "Orchestration cloud"],
            is_required=True,
        ),
    ]
    db.add_all(official_courses)
    db.commit()

    yield {
        "inst": inst,
        "ing_prog": ing_prog,
        "licence_prog": licence_prog,
        "cand_a": cand_a,
        "cand_b": cand_b,
        "headers_a": {"Authorization": f"Bearer {create_access_token(cand_a.id, cand_a.role)}"},
        "headers_b": {"Authorization": f"Bearer {create_access_token(cand_b.id, cand_b.role)}"},
    }

    dossier_ids = [
        row.id
        for row in db.query(EquivalenceDossier.id)
        .filter(EquivalenceDossier.candidate_id.in_([cand_a.id, cand_b.id]))
        .all()
    ]
    if dossier_ids:
        db.query(EquivalenceCourse).filter(EquivalenceCourse.dossier_id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
        db.query(EquivalenceDossier).filter(EquivalenceDossier.id.in_(dossier_ids)).delete(
            synchronize_session=False
        )
    db.query(ProgramCourse).filter(ProgramCourse.program_id.in_([ing_prog.id, licence_prog.id])).delete(
        synchronize_session=False
    )
    db.query(User).filter(User.id.in_([cand_a.id, cand_b.id])).delete(synchronize_session=False)
    db.query(Program).filter(Program.id.in_([ing_prog.id, licence_prog.id])).delete(
        synchronize_session=False
    )
    db.query(Institution).filter_by(id=inst.id).delete(synchronize_session=False)
    db.commit()


def test_compare_computes_matched_partial_missing_rate_and_cumulative_modules(client, db, env):
    # Candidate A has:
    # 1) Algorithmique 1 + Algorithmique 2 (cumul = 6 ECTS, 42h) -> should match ING-ALGO-1
    # 2) BDD (only 3 ECTS / 20h vs 6 ECTS / 40h) -> should be PARTIAL due to credit/hour deficit
    # 3) Droit des affaires (same 4 ECTS / 30h as Cloud, unrelated content) -> must NOT match ING-CLOUD-1!
    dossier = EquivalenceDossier(
        dossier_number=f"EQ-TEST-{uuid4().hex[:6]}",
        candidate_id=env["cand_a"].id,
        target_program_id=env["ing_prog"].id,
        academic_year="2026/2027",
        status="DRAFT",
    )
    db.add(dossier)
    db.flush()
    db.add_all(
        [
            EquivalenceCourse(
                dossier_id=dossier.id,
                code="L2-ALG1",
                title="Algorithmique 1",
                credits=3.0,
                hours_total=21.0,
                description="Complexité algorithmique et structures de données.",
                competencies=["Complexité algorithmique"],
                is_verified_by_candidate=True,
            ),
            EquivalenceCourse(
                dossier_id=dossier.id,
                code="L3-ALG2",
                title="Algorithmique 2",
                credits=3.0,
                hours_total=21.0,
                description="Arbres et algorithmes sur graphes.",
                competencies=["Algorithmes sur graphes"],
                is_verified_by_candidate=True,
            ),
            EquivalenceCourse(
                dossier_id=dossier.id,
                code="L2-BDD",
                title="Bases de données relationnelles",
                credits=3.0,
                hours_total=20.0,
                description="Modèle relationnel, SQL avancé et normalisation.",
                competencies=["SQL avancé", "Normalisation relationnelle"],
                is_verified_by_candidate=False,
            ),
            EquivalenceCourse(
                dossier_id=dossier.id,
                code="L2-DRT",
                title="Droit des affaires",
                credits=4.0,
                hours_total=30.0,
                description="Contrats commerciaux et droit des sociétés.",
                competencies=["Droit commercial"],
                is_verified_by_candidate=True,
            ),
        ]
    )
    db.commit()

    # Ownership check: Candidate B cannot compare Candidate A's dossier.
    assert (
        client.post(f"/api/equivalences/dossiers/{dossier.id}/compare", headers=env["headers_b"]).status_code
        == 403
    )

    res = client.post(
        f"/api/equivalences/dossiers/{dossier.id}/compare",
        headers=env["headers_a"],
    )
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["target_program_id"] == env["ing_prog"].id
    assert body["total_official_courses"] == 3
    assert body["matched_courses_count"] == 1
    assert body["partial_courses_count"] == 1
    assert body["missing_courses_count"] == 1
    assert 35.0 < body["indicative_equivalence_rate"] < 80.0
    assert body["official_credits_total"] == 16.0
    assert body["covered_credits_indicative"] > 0.0
    assert body["has_unverified_candidate_courses"] is True
    assert body["warnings"]

    by_code = {item["official_code"]: item for item in body["course_comparisons"]}
    algo = by_code["ING-ALGO-1"]
    assert algo["status"] == "MATCHED"
    assert len(algo["matched_candidate_courses"]) == 2
    assert algo["matched_candidate_credits"] == 6.0
    assert algo["matched_candidate_hours_total"] == 42.0

    bdd = by_code["ING-BDD-1"]
    assert bdd["status"] == "PARTIAL"
    assert bdd["credits_delta"] == -3.0
    assert bdd["hours_delta"] == -20.0
    assert "crédits" in bdd["explanation"].lower()

    cloud = by_code["ING-CLOUD-1"]
    assert cloud["status"] == "MISSING"
    assert cloud["overall_score"] == 0.0

    assert len(body["missing_courses"]) == 1
    assert body["missing_courses"][0]["code"] == "ING-CLOUD-1"
    assert len(body["unmatched_candidate_courses"]) == 1
    assert body["unmatched_candidate_courses"][0]["code"] == "L2-DRT"


def test_compare_adapts_when_credits_and_hours_are_missing_and_validates_target_program(client, db, env):
    dossier = EquivalenceDossier(
        dossier_number=f"EQ-SPARSE-{uuid4().hex[:6]}",
        candidate_id=env["cand_a"].id,
        target_program_id=env["ing_prog"].id,
        academic_year="2026/2027",
        status="DRAFT",
    )
    db.add(dossier)
    db.flush()
    db.add(
        EquivalenceCourse(
            dossier_id=dossier.id,
            title="BDD",
            credits=None,
            hours_total=None,
            is_verified_by_candidate=True,
        )
    )
    db.commit()

    # Non-engineering track rejected if explicitly targeted.
    res_bad_track = client.post(
        f"/api/equivalences/dossiers/{dossier.id}/compare?program_id={env['licence_prog'].id}",
        headers=env["headers_a"],
    )
    assert res_bad_track.status_code == 400
    assert res_bad_track.json()["error"]["code"] == "invalid_target_track"

    # Comparison succeeds using available criteria and warns about missing credits/hours.
    res = client.post(f"/api/equivalences/dossiers/{dossier.id}/compare", headers=env["headers_a"])
    assert res.status_code == 200, res.text
    body = res.json()
    by_code = {item["official_code"]: item for item in body["course_comparisons"]}
    bdd = by_code["ING-BDD-1"]
    assert bdd["criteria_used"] == ["content"]
    assert bdd["credits_ratio"] is None
    assert bdd["hours_ratio"] is None
    assert len(body["warnings"]) >= 2
