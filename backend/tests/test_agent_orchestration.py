"""Tests for Agent Orchestration Epic SA-59 (SA-62, SA-63, SA-65, SA-66, SA-67)."""

from datetime import date
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from main import app
from models.application import Application
from models.catalog import AdmissionCondition, Deadline, Institution, Program, TuitionFee
from models.user import User
from services.agent_guard_service import reset_rate_limits
from services.auth_service import create_access_token, hash_password


@pytest.fixture()
def agent_client():
    reset_rate_limits()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSessionLocal()
    try:
        iit = Institution(code="IIT", name_fr="Institut International de Technologie")
        isb = Institution(code="ISB", name_fr="Institut Supérieur de Business")
        db.add_all([iit, isb])
        db.flush()

        glid = Program(
            institution_id=iit.id,
            code="GLID",
            name_fr="Cycle Ingénieur Génie Logiciel et Informatique Décisionnelle",
            track="INGENIEUR",
            duration_years=3,
            language_of_instruction="FR",
            description_fr="Formation d'ingénieur en informatique, développement logiciel et IA.",
            career_outcomes_fr="Ingénieur logiciel, Data Engineer, Architecte IA",
            is_active=True,
        )
        fin = Program(
            institution_id=isb.id,
            code="LFIN",
            name_fr="Licence en Finance et Gestion",
            track="LICENCE",
            duration_years=3,
            language_of_instruction="EN",
            description_fr="Programme anglophone en finance d'entreprise et gestion.",
            career_outcomes_fr="Analyste financier, Contrôleur de gestion",
            is_active=True,
        )
        db.add_all([glid, fin])
        db.flush()

        db.add_all(
            [
                TuitionFee(
                    program_id=glid.id,
                    academic_year="2026/2027",
                    fee_type="ANNUEL",
                    amount=6500,
                    currency="TND",
                    source="Catalogue IIT 2026",
                ),
                TuitionFee(
                    program_id=fin.id,
                    academic_year="2026/2027",
                    fee_type="ANNUEL",
                    amount=4800,
                    currency="TND",
                    source="Catalogue ISB 2026",
                ),
                AdmissionCondition(
                    program_id=glid.id,
                    academic_year="2026/2027",
                    required_diploma="Cycle Préparatoire ou Licence Informatique",
                    condition_fr="Moyenne minimale recommandée : 12.0/20",
                    source="Règlement IIT 2026",
                ),
                AdmissionCondition(
                    program_id=fin.id,
                    academic_year="2026/2027",
                    required_diploma="Baccalauréat",
                    condition_fr="Baccalauréat ou équivalent avec moyenne >= 11.0/20",
                    source="Règlement ISB 2026",
                ),
                Deadline(
                    program_id=glid.id,
                    academic_year="2026/2027",
                    deadline_type="DEPOT_DOSSIER",
                    deadline_date=date(2026, 9, 15),
                    source="Calendrier IIT 2026",
                ),
            ]
        )

        candidat = User(
            id=uuid.uuid4(),
            email="candidat@smartcampus.tn",
            password_hash=hash_password("secret123"),
            role="CANDIDAT",
            first_name="Youssef",
            last_name="Ben Ali",
            is_active=True,
        )
        responsable = User(
            id=uuid.uuid4(),
            email="responsable.iit@smartcampus.tn",
            password_hash=hash_password("secret123"),
            role="RESPONSABLE",
            institution_id=iit.id,
            first_name="Salma",
            last_name="Trabelsi",
            is_active=True,
        )
        db.add_all([candidat, responsable])
        db.commit()
        db.refresh(candidat)
        db.refresh(responsable)
    finally:
        db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield {
            "client": client,
            "session_factory": TestingSessionLocal,
            "candidat": candidat,
            "responsable": responsable,
            "candidat_token": create_access_token(candidat.id, "CANDIDAT"),
            "responsable_token": create_access_token(responsable.id, "RESPONSABLE"),
        }
    app.dependency_overrides.clear()
    reset_rate_limits()
    engine.dispose()


def test_sa62_sa65_arabizi_fees_query_returns_exact_catalog_data(agent_client):
    client = agent_client["client"]
    resp = client.post(
        "/api/agent/ask",
        json={"query": "9addech les frais mta3 GLID ?", "session_id": "guest-1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["intent"] == "catalog_fees"
    assert "6500 TND" in body["answer"]
    assert any(t["tool_name"] == "catalog_fees" and t["status"] == "executed" for t in body["tool_calls"])
    assert any(c["source_type"] == "POSTGRES_CATALOG" for c in body["citations"])


def test_sa65_conditions_and_deadlines(agent_client):
    client = agent_client["client"]
    cond_resp = client.post(
        "/api/agent/ask",
        json={"query": "Quelles sont les conditions d'admission pour GLID ?", "session_id": "guest-2"},
    )
    assert cond_resp.status_code == 200
    assert "12.0/20" in cond_resp.json()["answer"]

    dl_resp = client.post(
        "/api/agent/ask",
        json={"query": "Quelle est la date limite pour GLID ?", "session_id": "guest-2"},
    )
    assert dl_resp.status_code == 200
    assert "2026-09-15" in dl_resp.json()["answer"]


def test_sa66_orientation_asks_clarification_when_profile_incomplete(agent_client):
    client = agent_client["client"]
    resp = client.post(
        "/api/agent/ask",
        json={"query": "Je veux une orientation pour choisir ma formation", "session_id": "guest-3"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["intent"] == "orientation_recommend"
    assert body["needs_clarification"] is True
    assert set(body["missing_profile_fields"]) >= {"diplome", "niveau", "domaine", "objectifs"}


def test_sa66_orientation_with_budget_and_language_recommends_matching_program(agent_client):
    client = agent_client["client"]
    resp = client.post(
        "/api/agent/ask",
        json={
            "query": "Orientez-moi selon mon profil",
            "session_id": "guest-4",
            "profile": {
                "diplome": "Licence Informatique",
                "niveau": "L3",
                "moyenne": 14.5,
                "domaine": "Informatique",
                "objectifs": "Devenir ingénieur",
                "budget_annuel": 7000,
                "langue_formation": "FR",
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["needs_clarification"] is False
    assert len(body["recommendations"]) >= 1
    top = body["recommendations"][0]
    assert top["program_code"] == "GLID"
    assert top["language"] == "FR"
    assert top["eligible"] is True


def test_sa63_guest_cannot_preregister_and_candidate_needs_explicit_confirmation(agent_client):
    client = agent_client["client"]

    # 1. Guest is blocked from pre_register
    guest_resp = client.post(
        "/api/agent/ask",
        json={"query": "Je veux me préinscrire en GLID", "session_id": "guest-5"},
    )
    assert guest_resp.status_code == 200
    assert guest_resp.json()["refused"] is True
    assert guest_resp.json()["pending_confirmation"] is None

    # 2. Authenticated candidate gets a pending_confirmation, no DB write yet
    headers = {"Authorization": f"Bearer {agent_client['candidat_token']}"}
    cand_resp = client.post(
        "/api/agent/ask",
        headers=headers,
        json={"query": "Je veux me préinscrire en GLID pour 2026"},
    )
    assert cand_resp.status_code == 200
    conf = cand_resp.json()["pending_confirmation"]
    assert conf is not None
    assert conf["tool_name"] == "pre_register"

    with agent_client["session_factory"]() as s:
        assert s.scalars(select(Application)).all() == []

    # 3. Explicit confirmation commits the Application record
    confirm_resp = client.post(
        "/api/agent/confirm",
        headers=headers,
        json={"confirmation_token": conf["confirmation_token"], "decision": "confirm"},
    )
    assert confirm_resp.status_code == 200
    confirm_body = confirm_resp.json()
    assert confirm_body["status"] == "confirmed"
    assert confirm_body["application"]["program_code"] == "GLID"

    with agent_client["session_factory"]() as s:
        apps = s.scalars(select(Application)).all()
        assert len(apps) == 1
        assert apps[0].status == "SUBMITTED"


def test_sa63_rate_limiting_blocks_repetitive_calls(agent_client):
    client = agent_client["client"]
    payload = {"query": "Quels sont les frais de GLID ?", "session_id": "spam-session"}
    statuses = []
    for _ in range(5):
        r = client.post("/api/agent/ask", json=payload)
        assert r.status_code == 200
        statuses.append(r.json()["tool_calls"][0]["status"])

    assert statuses[:4] == ["executed", "executed", "executed", "executed"]
    assert statuses[4] == "rate_limited"


def test_sa67_config_api_rbac_and_dynamic_tool_disable(agent_client):
    client = agent_client["client"]
    cand_headers = {"Authorization": f"Bearer {agent_client['candidat_token']}"}
    resp_headers = {"Authorization": f"Bearer {agent_client['responsable_token']}"}

    # Candidate cannot read or modify agent config
    assert client.get("/api/agent/config", headers=cand_headers).status_code == 403

    # Responsable can list and disable catalog_fees
    list_resp = client.get("/api/agent/config", headers=resp_headers)
    assert list_resp.status_code == 200
    assert any(t["tool_name"] == "catalog_fees" for t in list_resp.json())

    upd_resp = client.put(
        "/api/agent/config",
        headers=resp_headers,
        json={"tools": [{"tool_name": "catalog_fees", "is_enabled": False}]},
    )
    assert upd_resp.status_code == 200
    disabled_item = next(t for t in upd_resp.json() if t["tool_name"] == "catalog_fees")
    assert disabled_item["is_enabled"] is False

    # Disabled tool is blocked by SA-63 guard
    ask_resp = client.post(
        "/api/agent/ask",
        json={"query": "9addech les frais mta3 GLID ?", "session_id": "guest-after-disable"},
    )
    assert ask_resp.status_code == 200
    assert ask_resp.json()["refused"] is True
    assert ask_resp.json()["tool_calls"][0]["status"] == "blocked"


# ---------------------------------------------------------------------------
# Regression tests: routing, profile extraction, memory, eligibility, security
# ---------------------------------------------------------------------------

from types import SimpleNamespace

from services.agent_service import _detect_intents
from services.agent_tools_service import normalize_for_matching, parse_profile_from_text


def _intents(query: str, has_program: bool = False):
    return _detect_intents(normalize_for_matching(query), has_program=has_program)


@pytest.mark.parametrize(
    "query, expected",
    [
        ("j'ai un bac, je veux devenir médecin", {"diplome": "Baccalauréat", "domaine": "Santé & Médecine"}),
        ("je veux devenir avocat", {"domaine": "Droit & Sciences Juridiques", "objectifs": "Devenir avocat"}),
        ("je cherche une formation en gestion", {"domaine": "Gestion, Finance & Business"}),
        (
            "J'ai une licence et je veux devenir ingénieur, budget 7 000 TND, en anglais",
            {"diplome": "Licence", "objectifs": "Devenir ingénieur", "budget_annuel": 7000.0, "langue_formation": "EN"},
        ),
        ("J'ai le bac avec 13,5/20 de moyenne", {"diplome": "Baccalauréat", "moyenne": 13.5}),
    ],
)
def test_sa66_profile_extraction_uses_whole_words(query, expected):
    profile = parse_profile_from_text(query).model_dump(exclude_none=True)
    for key, value in expected.items():
        assert profile.get(key) == value, (query, profile)
    # 'j'ai' must not be read as 'AI', 'devenir' not as 'dev', 'en gestion' not as English.
    if "Informatique" not in str(expected):
        assert profile.get("domaine") != "Informatique & Génie Logiciel"
    if "langue_formation" not in expected:
        assert "langue_formation" not in profile


def test_sa62_routing_separates_questions_from_actions():
    assert "pre_register" not in _intents("Comment s'inscrire à GLID ?", has_program=True)
    assert "pre_register" not in _intents("Quels sont les frais d'inscription ?")
    assert "pre_register" in _intents("Je veux me préinscrire en GLID")
    assert "pre_register" in _intents("préinscris-moi en GLID")
    assert _intents("session de rattrapage") == ["rag_answer"]
    assert "catalog_fees" not in _intents("combien de temps dure la formation ?")
    assert "catalog_deadlines" in _intents("Quand commence la rentrée ?")


def test_sa66_orientation_remembers_profile_across_turns(agent_client):
    client = agent_client["client"]
    sid = "guest-memory"

    first = client.post("/api/agent/ask", json={"query": "Je veux une orientation", "session_id": sid}).json()
    assert first["needs_clarification"] is True
    assert set(first["missing_profile_fields"]) == {"diplome", "niveau", "domaine", "objectifs"}

    # The answer has no orientation keyword: memory must route it back to orientation.
    second = client.post("/api/agent/ask", json={"query": "J'ai le bac avec 13/20", "session_id": sid}).json()
    assert second["intent"] == "orientation_recommend"
    assert set(second["missing_profile_fields"]) == {"domaine", "objectifs"}

    third = client.post(
        "/api/agent/ask",
        json={"query": "informatique, je cherche un emploi de développeur", "session_id": sid},
    ).json()
    assert third["needs_clarification"] is False
    recs = {r["program_code"]: r for r in third["recommendations"]}
    # GLID requires a prépa or a licence: a bac holder is not eligible, and eligible programs rank first.
    assert recs["GLID"]["eligible"] is False
    assert third["recommendations"][0]["eligible"] is True
    assert third["profile"]["diplome"] == "Baccalauréat"
    assert "QCM" not in third["answer"]  # no invented ML score

    # Another conversation does not see this profile.
    other = client.post("/api/agent/ask", json={"query": "Je veux une orientation", "session_id": "guest-other"}).json()
    assert other["needs_clarification"] is True
    assert "diplome" in other["missing_profile_fields"]


def test_sa62_how_to_apply_question_does_not_prepare_preregistration(agent_client, monkeypatch):
    import services.agent_service as agent_service

    monkeypatch.setattr(
        agent_service,
        "grounded_answer",
        lambda *a, **k: SimpleNamespace(refused=False, answer="Procédure d'inscription (extrait).", citations=[]),
    )
    client = agent_client["client"]
    headers = {"Authorization": f"Bearer {agent_client['candidat_token']}"}
    body = client.post("/api/agent/ask", headers=headers, json={"query": "Comment s'inscrire en GLID ?"}).json()
    assert body["pending_confirmation"] is None
    assert body["refused"] is False
    tools = [t["tool_name"] for t in body["tool_calls"]]
    assert "pre_register" not in tools
    assert "catalog_conditions" in tools


def test_sa63_confirmation_rechecks_config_after_tool_disabled(agent_client):
    client = agent_client["client"]
    cand = {"Authorization": f"Bearer {agent_client['candidat_token']}"}
    resp = {"Authorization": f"Bearer {agent_client['responsable_token']}"}

    conf = client.post("/api/agent/ask", headers=cand, json={"query": "Je veux me préinscrire en GLID"}).json()[
        "pending_confirmation"
    ]
    assert conf is not None

    upd = client.put("/api/agent/config", headers=resp, json={"tools": [{"tool_name": "pre_register", "is_enabled": False}]})
    assert upd.status_code == 200

    confirm = client.post(
        "/api/agent/confirm",
        headers=cand,
        json={"confirmation_token": conf["confirmation_token"], "decision": "confirm"},
    )
    assert confirm.status_code == 403
    with agent_client["session_factory"]() as s:
        assert s.scalars(select(Application)).all() == []


def test_sa67_config_cannot_weaken_mutating_tool(agent_client):
    client = agent_client["client"]
    resp = {"Authorization": f"Bearer {agent_client['responsable_token']}"}
    no_confirm = client.put(
        "/api/agent/config",
        headers=resp,
        json={"tools": [{"tool_name": "pre_register", "requires_confirmation": False}]},
    )
    assert no_confirm.status_code == 400
    guests = client.put(
        "/api/agent/config",
        headers=resp,
        json={"tools": [{"tool_name": "pre_register", "allowed_roles": ["CANDIDAT", "INVITE"]}]},
    )
    assert guests.status_code == 400


def test_sa52_agent_answers_in_detected_language(agent_client):
    client = agent_client["client"]
    body = client.post(
        "/api/agent/ask", json={"query": "What are the tuition fees for GLID?", "session_id": "guest-en"}
    ).json()
    assert body["language"] == "en"
    assert "Official published fees" in body["answer"]
    assert "6500 TND" in body["answer"]


def test_sa65_program_codes_with_hyphens_and_full_names_are_recognized(agent_client):
    from services.agent_tools_service import find_program_codes

    with agent_client["session_factory"]() as s:
        iit = s.scalar(select(Institution).where(Institution.code == "IIT"))
        s.add(
            Program(
                institution_id=iit.id,
                code="LIC-INFO-FR",
                name_fr="Licence en Informatique",
                track="LICENCE",
                duration_years=3,
                language_of_instruction="FR",
                is_active=True,
            )
        )
        s.commit()
        assert find_program_codes(s, "Quels sont les frais de LIC-INFO-FR ?") == ["LIC-INFO-FR"]
        assert find_program_codes(s, "les frais de la licence en informatique") == ["LIC-INFO-FR"]
        assert find_program_codes(s, "les frais de la licence") == []
