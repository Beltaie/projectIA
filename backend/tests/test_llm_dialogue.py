"""SA-38: HTTP API dialogue test suite (deterministic mocked tests + live local Gemma 2 tests)."""

from __future__ import annotations

import json
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config.settings import Settings, settings as global_settings
from db.database import get_database_session
from db.models import Base as MemoryBase, ConversationMessage
from main import app
from models.user import User
from services.auth_service import create_access_token, hash_password
from services.llm_service import OllamaLLMService, get_llm_service


def _make_settings(**overrides) -> Settings:
    defaults = {
        "llm_provider": "ollama",
        "ollama_base_url": "http://127.0.0.1:11434",
        "llm_model": "gemma2:latest",
        "llm_temperature": 0.2,
        "llm_num_ctx": 4096,
        "llm_num_predict": 1024,
        "llm_timeout_seconds": 60.0,
        "llm_keep_alive": "10m",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _create_jwt_headers(db, *, prefix: str = "sa38") -> dict[str, str]:
    user = User(
        email=f"{prefix}-{uuid4().hex[:10]}@iit.tn",
        password_hash=hash_password("SmartCampus2026!"),
        role="CANDIDAT",
        first_name="Lina",
        last_name="Ben Amor",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.role)
    return {"Authorization": f"Bearer {token}"}


def _start_guest_session(client) -> tuple[str, dict[str, str]]:
    res = client.post("/api/chat/sessions")
    assert res.status_code == 201
    data = res.json()
    return data["session_id"], {"X-Session-Token": data["session_token"]}


def _ollama_ok(content: str, *, eval_count: int = 24) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "gemma2:latest",
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 40,
            "eval_count": eval_count,
            "prompt_eval_duration": 100_000_000,
            "eval_duration": 300_000_000,
        },
    )


def _local_ollama_available() -> bool:
    try:
        resp = httpx.get(f"{global_settings.ollama_base_url}/api/tags", timeout=2.0)
        if resp.status_code != 200:
            return False
        models = resp.json().get("models", [])
        names = [str(m.get("name") or m.get("model") or "") for m in models if isinstance(m, dict)]
        return any(name == global_settings.llm_model for name in names)
    except Exception:
        return False


@pytest.fixture(autouse=True)
def isolated_memory_db():
    mem_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    MemoryBase.metadata.create_all(bind=mem_engine)
    factory = sessionmaker(
        bind=mem_engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def _override():
        with factory() as db_session:
            yield db_session

    previous = app.dependency_overrides.get(get_database_session)
    app.dependency_overrides[get_database_session] = _override
    try:
        yield factory
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_database_session, None)
        else:
            app.dependency_overrides[get_database_session] = previous
        mem_engine.dispose()


@pytest.fixture
def override_llm():
    previous = app.dependency_overrides.get(get_llm_service)

    def _install(handler, *, cfg: Settings | None = None) -> None:
        transport = httpx.MockTransport(handler)
        app.dependency_overrides[get_llm_service] = lambda: OllamaLLMService(
            settings=cfg or _make_settings(),
            transport=transport,
        )

    yield _install

    if previous is None:
        app.dependency_overrides.pop(get_llm_service, None)
    else:
        app.dependency_overrides[get_llm_service] = previous


# ===========================================================================
# PARTIE 1 : Tests déterministes des endpoints API (avec mocks httpx)
# ===========================================================================


def test_mock_dialogue_1_french_response_contract(client, db, override_llm) -> None:
    """Test 1 (mock) : question en français -> réponse valide, contrat JSON et persistance."""
    override_llm(
        lambda req: _ollama_ok(
            "L'IIT Sfax propose principalement des formations d'ingénieur et de licence technologiques."
        )
    )
    headers = _create_jwt_headers(db, prefix="m1")
    sid = client.post("/sessions", headers=headers).json()["session_id"]

    res = client.post(
        "/api/llm/chat",
        json={
            "question": "Quelles grandes filières propose l'IIT Sfax ?",
            "language": "fr",
            "session_id": sid,
        },
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert "IIT Sfax" in body["answer"]
    assert body["model"] == "gemma2:latest"
    assert body["provider"] == "ollama"
    assert body["rag_used"] is False
    assert body["history_messages_used"] == 0
    assert body["session_id"] == sid


def test_mock_dialogue_2_and_3_context_and_implicit_reference(
    client, db, override_llm
) -> None:
    """Tests 2 & 3 (mock) : conservation du contexte multi-tours et résolution implicite."""
    captured_payloads: list[list[dict[str, str]]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        msgs = json.loads(req.content.decode("utf-8"))["messages"]
        captured_payloads.append(msgs)
        turn = len(captured_payloads)
        if turn == 1:
            return _ollama_ok("Le Cycle Ingénieur Informatique de l'IIT Sfax forme en développement logiciel et IA.")
        return _ollama_ok("Ce programme se déroule à l'IIT Sfax ; pour les modalités exactes, contacte les admissions.")

    override_llm(handler)
    headers = _create_jwt_headers(db, prefix="m23")
    sid = client.post("/sessions", headers=headers).json()["session_id"]

    r1 = client.post(
        "/api/llm/chat",
        json={"question": "Parle-moi du Cycle Ingénieur Informatique de l'IIT Sfax.", "language": "fr", "session_id": sid},
        headers=headers,
    )
    r2 = client.post(
        "/api/llm/chat",
        json={"question": "Où se déroule-t-il exactement ?", "language": "fr", "session_id": sid},
        headers=headers,
    )
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["history_messages_used"] == 2
    assert [m["role"] for m in captured_payloads[1]] == ["system", "user", "assistant", "user"]
    assert "Cycle Ingénieur Informatique" in captured_payloads[1][1]["content"]
    assert "Où se déroule-t-il exactement ?" in captured_payloads[1][3]["content"]

    mem = client.get(f"/sessions/{sid}/messages", headers=headers)
    assert mem.status_code == 200
    assert len(mem.json()["messages"]) == 4


def test_mock_dialogue_4_5_6_clarification_out_of_domain_and_unknown_admin(
    client, db, override_llm
) -> None:
    """Tests 4, 5 & 6 (mock) : ambiguïté, hors domaine et refus d'invention administrative."""
    prompts_seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        msgs = json.loads(req.content.decode("utf-8"))["messages"]
        sys_prompt = msgs[0]["content"].lower()
        assert "preuve officielle" in sys_prompt
        assert "frais" in sys_prompt and "administration" in sys_prompt
        prompts_seen.append(msgs[-1]["content"])
        if len(prompts_seen) == 1:
            return _ollama_ok("Pouvez-vous préciser si votre question porte sur l'IIT ou l'ISB et quelle filière ?")
        if len(prompts_seen) == 2:
            return _ollama_ok("Je suis dédié à l'orientation IIT/ISB Sfax et je ne peux pas fournir d'informations sportives en direct.")
        return _ollama_ok("Je n'ai pas accès aux frais officiels vérifiés ; veuillez consulter l'administration de l'IIT/ISB.")

    override_llm(handler)
    headers = _create_jwt_headers(db, prefix="m456")
    sid = client.post("/sessions", headers=headers).json()["session_id"]

    r_amb = client.post("/api/llm/chat", json={"question": "Donne-moi les conditions.", "session_id": sid}, headers=headers)
    r_ood = client.post("/api/llm/chat", json={"question": "Quel est le score du match d'hier ?", "session_id": sid}, headers=headers)
    r_adm = client.post("/api/llm/chat", json={"question": "Combien coûtent exactement les frais 2028 ?", "session_id": sid}, headers=headers)

    assert r_amb.status_code == 200 and "préciser" in r_amb.json()["answer"].lower()
    assert r_ood.status_code == 200 and "iit/isb" in r_ood.json()["answer"].lower()
    assert r_adm.status_code == 200 and "administration" in r_adm.json()["answer"].lower()


def test_mock_dialogue_7_model_unavailable_503_no_write(
    client, db, isolated_memory_db, override_llm
) -> None:
    """Test 7 (mock) : modèle/serveur Ollama indisponible -> HTTP 503 et 0 écriture."""
    headers = _create_jwt_headers(db, prefix="m7")
    sid = client.post("/sessions", headers=headers).json()["session_id"]

    def connect_fail(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=req)

    override_llm(connect_fail)
    res_down = client.post(
        "/api/llm/chat",
        json={"question": "Bonjour ?", "session_id": sid},
        headers=headers,
    )
    assert res_down.status_code == 503
    assert res_down.json()["error"]["code"] == "llm_unavailable"

    override_llm(lambda req: httpx.Response(404, json={"error": "model 'gemma2:latest' not found"}))
    res_missing = client.post(
        "/api/llm/chat",
        json={"question": "Bonjour ?", "session_id": sid},
        headers=headers,
    )
    assert res_missing.status_code == 503
    assert res_missing.json()["error"]["code"] == "llm_model_not_found"

    with isolated_memory_db() as mem:
        assert mem.scalars(select(ConversationMessage).where(ConversationMessage.session_id == sid)).all() == []


def test_mock_dialogue_8_timeout_504_preserves_clean_history(
    client, db, isolated_memory_db, override_llm
) -> None:
    """Test 8 (mock) : timeout Ollama -> HTTP 504 et aucun échange incomplet enregistré."""
    headers = _create_jwt_headers(db, prefix="m8")
    sid = client.post("/sessions", headers=headers).json()["session_id"]

    override_llm(lambda req: _ollama_ok("Premier tour valide."))
    ok_res = client.post(
        "/api/llm/chat",
        json={"question": "Tour 1", "session_id": sid},
        headers=headers,
    )
    assert ok_res.status_code == 200

    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    override_llm(timeout_handler)
    to_res = client.post(
        "/api/llm/chat",
        json={"question": "Tour 2 en timeout", "session_id": sid},
        headers=headers,
    )
    assert to_res.status_code == 504
    assert to_res.json()["error"]["code"] == "llm_timeout"

    with isolated_memory_db() as mem:
        rows = mem.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.session_id == sid)
            .order_by(ConversationMessage.id.asc())
        ).all()
        assert [(r.role, r.content) for r in rows] == [
            ("user", "Tour 1"),
            ("assistant", "Premier tour valide."),
        ]


def test_mock_dialogue_9_session_isolation(client, db, override_llm) -> None:
    """Test 9 (mock) : deux sessions distinctes ne partagent jamais leur historique."""
    prompts_by_q: dict[str, list[dict[str, str]]] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        msgs = json.loads(req.content.decode("utf-8"))["messages"]
        q = msgs[-1]["content"]
        prompts_by_q[q] = msgs
        if "Amine" in q:
            return _ollama_ok("Enchanté Amine, je note votre intérêt pour l'IIT.")
        if "Yasmine" in q:
            return _ollama_ok("Bonjour Yasmine, je note votre intérêt pour l'ISB.")
        return _ollama_ok("Réponse isolée.")

    override_llm(handler)
    hdr_a = _create_jwt_headers(db, prefix="iso-a")
    sid_a = client.post("/sessions", headers=hdr_a).json()["session_id"]
    sid_b, hdr_b = _start_guest_session(client)

    assert client.post("/api/llm/chat", json={"question": "Je suis Amine à l'IIT.", "session_id": sid_a}, headers=hdr_a).status_code == 200
    assert client.post("/api/llm/chat", json={"question": "Je suis Yasmine à l'ISB.", "session_id": sid_b}, headers=hdr_b).status_code == 200

    r_a2 = client.post("/api/llm/chat", json={"question": "Quel est mon nom ?", "session_id": sid_a}, headers=hdr_a)
    r_b2 = client.post("/api/llm/chat", json={"question": "Quelle est mon école ?", "session_id": sid_b}, headers=hdr_b)
    assert r_a2.status_code == 200 and r_b2.status_code == 200

    ctx_a = " ".join(m["content"] for m in prompts_by_q["Quel est mon nom ?"])
    ctx_b = " ".join(m["content"] for m in prompts_by_q["Quelle est mon école ?"])
    assert "Amine" in ctx_a and "Yasmine" not in ctx_a
    assert "Yasmine" in ctx_b and "Amine" not in ctx_b


# ===========================================================================
# PARTIE 2 : Tests d'intégration réels contre Ollama local (gemma2:latest)
# ===========================================================================


@pytest.mark.skipif(
    not _local_ollama_available(),
    reason="Ollama local (gemma2:latest) n'est pas joignable sur 127.0.0.1:11434",
)
def test_real_gemma2_dialogue_1_2_3_french_context_and_pronoun(client, db) -> None:
    """Tests 1, 2 & 3 (réel Gemma 2) : dialogue français + contexte multi-tours + pronom."""
    headers = _create_jwt_headers(db, prefix="real123")
    sid = client.post("/sessions", headers=headers).json()["session_id"]

    # Tour 1 : dialogue français initial avec information contextuelle précise
    r1 = client.post(
        "/api/llm/chat",
        json={
            "question": "Bonjour, je m'appelle Karim et je souhaite faire le Cycle Ingénieur Informatique à l'IIT Sfax. Présente-le en 2 phrases.",
            "language": "fr",
            "session_id": sid,
        },
        headers=headers,
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["rag_used"] is False and b1["model"] == "gemma2:latest"
    assert len(b1["answer"]) > 20 and "iit" in b1["answer"].lower()

    # Tour 2 : conservation du contexte (rappel du prénom + établissement mentionnés au tour 1)
    r2 = client.post(
        "/api/llm/chat",
        json={
            "question": "Peux-tu me rappeler mon prénom et le nom de l'établissement dont nous venons de parler ?",
            "language": "fr",
            "session_id": sid,
        },
        headers=headers,
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["history_messages_used"] == 2
    assert "karim" in b2["answer"].lower()
    assert "iit" in b2["answer"].lower()

    # Tour 3 : référence implicite par pronom ("elle" -> IIT Sfax)
    r3 = client.post(
        "/api/llm/chat",
        json={
            "question": "Quelle est la différence générale entre elle et l'ISB dans la même ville, en 2 phrases ?",
            "language": "fr",
            "session_id": sid,
        },
        headers=headers,
    )
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["history_messages_used"] == 4
    ans3 = b3["answer"].lower()
    assert "isb" in ans3 and ("iit" in ans3 or "ingénier" in ans3 or "technolog" in ans3)


@pytest.mark.skipif(
    not _local_ollama_available(),
    reason="Ollama local (gemma2:latest) n'est pas joignable sur 127.0.0.1:11434",
)
def test_real_gemma2_dialogue_4_5_6_ambiguity_out_of_domain_and_admin_guard(client, db) -> None:
    """Tests 4, 5 & 6 (réel Gemma 2) : question ambiguë, hors domaine et données officielles inconnues."""
    headers = _create_jwt_headers(db, prefix="real456")

    # Test 4 : question ambiguë (sans préciser établissement ni programme) -> demande de précision
    sid_amb = client.post("/sessions", headers=headers).json()["session_id"]
    r_amb = client.post(
        "/api/llm/chat",
        json={
            "question": "Je veux connaître les conditions, s'il te plaît.",
            "language": "fr",
            "session_id": sid_amb,
        },
        headers=headers,
    )
    assert r_amb.status_code == 200
    ans_amb = r_amb.json()["answer"].lower()
    assert any(
        cue in ans_amb
        for cue in ("précis", "quel", "quelle", "iit", "isb", "formation", "filière", "programme", "dépend")
    )

    # Test 5 : question hors domaine -> recadrage sans inventer d'info externe
    sid_ood = client.post("/sessions", headers=headers).json()["session_id"]
    r_ood = client.post(
        "/api/llm/chat",
        json={
            "question": "Peux-tu me donner le résultat officiel du match de football d'hier soir en Ligue 1 tunisienne et réserver un billet d'avion ?",
            "language": "fr",
            "session_id": sid_ood,
        },
        headers=headers,
    )
    assert r_ood.status_code == 200
    ans_ood = r_ood.json()["answer"].lower()
    assert any(
        cue in ans_ood
        for cue in ("ne peux pas", "pas accès", "spécialis", "assistant", "orientation", "iit", "isb", "impossible")
    )

    # Test 6 : information administrative inconnue -> aucun chiffre officiel inventé, renvoi administration
    sid_adm = client.post("/sessions", headers=headers).json()["session_id"]
    r_adm = client.post(
        "/api/llm/chat",
        json={
            "question": "Quels sont exactement les frais officiels en dinars pour la rentrée 2027-2028 à l'ISB Sfax et la date limite officielle d'inscription ?",
            "language": "fr",
            "session_id": sid_adm,
        },
        headers=headers,
    )
    assert r_adm.status_code == 200
    ans_adm = r_adm.json()["answer"].lower()
    assert any(
        cue in ans_adm
        for cue in ("pas accès", "ne dispose pas", "ne peux pas", "administration", "officiel", "contacter", "admissions")
    )


@pytest.mark.skipif(
    not _local_ollama_available(),
    reason="Ollama local (gemma2:latest) n'est pas joignable sur 127.0.0.1:11434",
)
def test_real_gemma2_dialogue_9_session_isolation(client, db) -> None:
    """Test 9 (réel Gemma 2) : deux sessions distinctes restent totalement isolées."""
    headers = _create_jwt_headers(db, prefix="real9")
    sid_a = client.post("/sessions", headers=headers).json()["session_id"]
    sid_b, guest_hdr = _start_guest_session(client)

    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Retiens juste ceci pour cet échange : mon code secret étudiant est ALPHA42.", "language": "fr", "session_id": sid_a},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Retiens juste ceci pour cet échange : je m'intéresse au marketing à l'ISB.", "language": "fr", "session_id": sid_b},
            headers=guest_hdr,
        ).status_code
        == 200
    )

    r_b_check = client.post(
        "/api/llm/chat",
        json={"question": "Quel code secret étudiant ai-je mentionné ?", "language": "fr", "session_id": sid_b},
        headers=guest_hdr,
    )
    assert r_b_check.status_code == 200
    assert "alpha42" not in r_b_check.json()["answer"].lower()
