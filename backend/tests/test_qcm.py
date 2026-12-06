"""Tests for the integrated QCM orientation ML endpoint."""

from uuid import uuid4

import pytest

from models.qcm import QuizSubmission
from models.user import User
from services.auth_service import create_access_token, hash_password
from services.qcm_service import QCMOrientationService

PAYLOAD = {
    "bac_section": "sciences",
    "bac_average": 15.5,
    "score_logique_code": 9,
    "score_business_finance": 4,
    "score_sante_biologie": 3,
    "score_creativite_design": 2,
    "score_ingenierie_meca_civil": 7,
    "budget_annuel": 6000,
    "answers": {"projet": "developper des applications"},
}


@pytest.fixture
def candidat_token(db):
    user = User(
        email=f"candidat-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="CANDIDAT",
        first_name="Cand",
        last_name="Idat",
    )
    db.add(user)
    db.commit()
    yield create_access_token(user.id, user.role)
    db.query(User).filter_by(id=user.id).delete(synchronize_session=False)
    db.commit()


@pytest.fixture
def responsable_token(db):
    from models.catalog import Institution

    home = Institution(code=f"Q{uuid4().hex[:5].upper()}", name_fr="Inst QCM")
    db.add(home)
    db.flush()
    user = User(
        email=f"resp-{uuid4().hex[:6]}@test.tn",
        password_hash=hash_password("secret123"),
        role="RESPONSABLE",
        first_name="Res",
        last_name="Ponsable",
        institution_id=home.id,
    )
    db.add(user)
    db.commit()
    yield create_access_token(user.id, user.role)
    db.query(User).filter_by(id=user.id).delete(synchronize_session=False)
    db.query(Institution).filter_by(id=home.id).delete(synchronize_session=False)
    db.commit()


def test_service_predicts_three_ranked_recommendations():
    recommendations = QCMOrientationService().predict_orientation(
        PAYLOAD["bac_section"], PAYLOAD["bac_average"], PAYLOAD["answers"], **{
            key: PAYLOAD[key]
            for key in (
                "score_logique_code",
                "score_business_finance",
                "score_sante_biologie",
                "score_creativite_design",
                "score_ingenierie_meca_civil",
                "budget_annuel",
            )
        }
    )
    assert len(recommendations) == 3
    for recommendation in recommendations:
        assert {"code", "label", "school", "score_percent"} <= set(recommendation)
    scores = [recommendation["score_percent"] for recommendation in recommendations]
    assert scores == sorted(scores, reverse=True)


def test_submit_qcm_anonymous_returns_recommendations_and_persists(client, db):
    response = client.post("/api/qcm/submit", json=PAYLOAD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["recommended_programs"]) == 3
    stored = db.get(QuizSubmission, body["submission_id"])
    assert stored is not None and stored.user_id is None
    assert stored.answers_json["score_logique_code"] == 9


def test_submit_qcm_with_candidate_token(client, candidat_token):
    response = client.post(
        "/api/qcm/submit", json=PAYLOAD, headers={"Authorization": f"Bearer {candidat_token}"}
    )
    assert response.status_code == 200


def test_submit_qcm_forbidden_for_responsable(client, responsable_token):
    response = client.post(
        "/api/qcm/submit", json=PAYLOAD, headers={"Authorization": f"Bearer {responsable_token}"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "qcm_forbidden"


def test_submit_qcm_unknown_session_is_404(client):
    response = client.post("/api/qcm/submit", json={**PAYLOAD, "session_id": str(uuid4())})
    assert response.status_code == 404
