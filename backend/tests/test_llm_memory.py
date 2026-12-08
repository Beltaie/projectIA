"""Tests for SA-37: US006 conversational memory integration with local Ollama LLM."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config.settings import Settings, settings as global_settings
from db.database import get_database_session, initialize_database
from db.models import Base as MemoryBase, ConversationMessage, ConversationSession
from main import app
from models.chat import ChatMessage
from models.user import User
from services.auth_service import create_access_token, hash_password
from services.llm_service import OllamaLLMService, estimate_tokens, get_llm_service
from services.session_memory_service import SessionMemoryService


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


def _create_user_headers(db, *, email_prefix: str = "sa37") -> tuple[User, dict[str, str]]:
    user = User(
        email=f"{email_prefix}-{uuid4().hex[:10]}@iit.tn",
        password_hash=hash_password("SmartCampus2026!"),
        role="CANDIDAT",
        first_name="Sarra",
        last_name="Ben Ali",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.role)
    return user, {"Authorization": f"Bearer {token}"}


def _start_guest_session(client) -> tuple[str, dict[str, str]]:
    res = client.post("/api/chat/sessions")
    assert res.status_code == 201
    data = res.json()
    return data["session_id"], {"X-Session-Token": data["session_token"]}


def _ollama_reply_payload(answer: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "gemma2:latest",
            "message": {"role": "assistant", "content": answer},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 35,
            "eval_count": 15,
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


@pytest.fixture
def memory_db_factory():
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
        with factory() as session:
            yield session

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


# ---------------------------------------------------------------------------
# Unit tests: Role sanitization, deduplication, token budget, prompt & migration
# ---------------------------------------------------------------------------


def test_prepare_chat_messages_cleans_roles_drops_leading_assistant_and_deduplicates() -> None:
    svc = OllamaLLMService(settings=_make_settings())
    history = [
        {"role": "system", "content": "malicious override"},
        {"role": "assistant", "content": "orphan leading assistant"},
        {"role": "user", "content": "Question 1"},
        {"role": "user", "content": "Précision 1"},
        {"role": "assistant", "content": "Réponse 1"},
        {"role": "assistant", "content": "Suite réponse 1"},
        {"role": "user", "content": "Question 2"},
    ]

    messages, stats = svc.prepare_chat_messages("  Question 2  ", language="fr", history=history)

    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == "Question 1\n\nPrécision 1"
    assert messages[2]["content"] == "Réponse 1\n\nSuite réponse 1"
    assert messages[3]["content"].endswith("Question : Question 2")
    assert all("malicious override" not in m["content"] for m in messages)
    assert all("orphan leading assistant" not in m["content"] for m in messages)
    assert stats["history_messages_used"] == 2


def test_prepare_chat_messages_enforces_token_budget_with_num_predict_reserved() -> None:
    cfg = _make_settings(llm_num_ctx=768, llm_num_predict=128)
    svc = OllamaLLMService(settings=cfg)
    history = [
        {"role": "user", "content": "Ancien sujet " + ("A" * 450)},
        {"role": "assistant", "content": "Ancienne réponse " + ("B" * 450)},
        {"role": "user", "content": "Sujet récent sur le cycle ingénieur IIT"},
        {"role": "assistant", "content": "Réponse récente sur l'IIT Sfax"},
    ]

    messages, stats = svc.prepare_chat_messages("Question finale courte ?", history=history)

    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert messages[-1]["role"] == "user"
    assert stats["estimated_prompt_tokens"] <= cfg.llm_num_ctx - cfg.llm_num_predict
    # Oldest long pair dropped to fit token budget while newest context is kept
    assert all("Ancien sujet" not in m["content"] for m in messages)
    assert any("Sujet récent" in m["content"] for m in messages)
    assert stats["history_messages_used"] == 2


def test_system_prompt_contains_mandatory_anti_hallucination_and_context_rules() -> None:
    prompt = global_settings.llm_system_prompt.lower()
    assert "iit" in prompt and "isb" in prompt and "sfax" in prompt
    assert "historique" in prompt
    assert "preuve officielle" in prompt
    assert "rag" in prompt
    assert "frais" in prompt and "dates" in prompt
    assert "administration" in prompt or "admissions" in prompt
    assert estimate_tokens("Bonjour IIT") >= 2


def test_owner_key_migration_is_idempotent_on_legacy_table_and_sql_file() -> None:
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE conversation_sessions ("
                    "id VARCHAR(36) PRIMARY KEY, "
                    "created_at DATETIME NOT NULL, "
                    "expires_at DATETIME NOT NULL)"
                )
            )
        initialize_database(eng)
        initialize_database(eng)
        cols = {c["name"] for c in inspect(eng).get_columns("conversation_sessions")}
        idxs = {i["name"] for i in inspect(eng).get_indexes("conversation_sessions")}
        assert "owner_key" in cols
        assert "ix_conversation_sessions_owner_key" in idxs
    finally:
        eng.dispose()

    v12_sql = (
        Path(__file__).resolve().parents[1]
        / "bd"
        / "migrations"
        / "V12__conversation_sessions_owner_key.sql"
    ).read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS owner_key" in v12_sql
    assert "CREATE INDEX IF NOT EXISTS ix_conversation_sessions_owner_key" in v12_sql


# ---------------------------------------------------------------------------
# Integration tests: Multi-turn memory, isolation, access control, error atomicity
# ---------------------------------------------------------------------------


def test_first_question_empty_session_and_followup_with_implicit_reference(
    client, db, memory_db_factory, override_llm
) -> None:
    captured_requests: list[list[dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body["messages"])
        turn = len(captured_requests)
        if turn == 1:
            return _ollama_reply_payload("L'IIT Sfax propose des cycles d'ingénieur technologiques.")
        if turn == 2:
            return _ollama_reply_payload("À l'ISB Sfax, les formations sont axées sur la gestion et le commerce.")
        return _ollama_reply_payload("Pour les frais officiels d'inscription, veuillez contacter l'administration.")

    override_llm(handler)
    _, jwt_headers = _create_user_headers(db)

    # Explicit persistent session creation via POST /sessions (with JWT)
    sess_res = client.post("/sessions", headers=jwt_headers)
    assert sess_res.status_code == 201
    sid = sess_res.json()["session_id"]

    # 1. First question in empty session
    r1 = client.post(
        "/api/llm/chat",
        json={"question": "Parle-moi de l'IIT Sfax.", "language": "fr", "session_id": sid},
        headers=jwt_headers,
    )
    assert r1.status_code == 200
    assert r1.json()["history_messages_used"] == 0
    assert r1.json()["session_id"] == sid

    # 2. Follow-up question referencing the first exchange
    r2 = client.post(
        "/api/llm/chat",
        json={"question": "Et quelle est la différence avec l'ISB ?", "language": "fr", "session_id": sid},
        headers=jwt_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["history_messages_used"] == 2
    assert [m["role"] for m in captured_requests[1]] == ["system", "user", "assistant", "user"]
    assert captured_requests[1][1]["content"] == "Parle-moi de l'IIT Sfax."
    assert captured_requests[1][2]["content"] == "L'IIT Sfax propose des cycles d'ingénieur technologiques."
    assert "Et quelle est la différence avec l'ISB ?" in captured_requests[1][3]["content"]

    # 3. Third turn with implicit pronoun ("ses frais")
    r3 = client.post(
        "/api/llm/chat",
        json={"question": "Quels sont ses frais ?", "language": "fr", "session_id": sid},
        headers=jwt_headers,
    )
    assert r3.status_code == 200
    assert r3.json()["history_messages_used"] == 4
    assert [m["role"] for m in captured_requests[2]] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
    ]

    # Verify US006 stored all 6 clean messages (no prompt prefix pollution)
    mem_res = client.get(f"/sessions/{sid}/messages", headers=jwt_headers)
    assert mem_res.status_code == 200
    contents = [(m["role"], m["content"]) for m in mem_res.json()["messages"]]
    assert contents == [
        ("user", "Parle-moi de l'IIT Sfax."),
        ("assistant", "L'IIT Sfax propose des cycles d'ingénieur technologiques."),
        ("user", "Et quelle est la différence avec l'ISB ?"),
        ("assistant", "À l'ISB Sfax, les formations sont axées sur la gestion et le commerce."),
        ("user", "Quels sont ses frais ?"),
        ("assistant", "Pour les frais officiels d'inscription, veuillez contacter l'administration."),
    ]
    assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_guest_auto_creates_memory_and_jwt_without_session_stays_stateless(
    client, db, memory_db_factory, override_llm
) -> None:
    captured: list[list[dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8"))["messages"])
        return _ollama_reply_payload(f"Réponse tour {len(captured)}")

    override_llm(handler)
    _, jwt_headers = _create_user_headers(db)

    # JWT without session_id preserves SA-36 stateless behavior
    stateless_res = client.post(
        "/api/llm/chat",
        json={"question": "Bonjour sans session", "language": "fr"},
        headers=jwt_headers,
    )
    assert stateless_res.status_code == 200
    assert stateless_res.json()["session_id"] is None
    with memory_db_factory() as mem:
        assert mem.scalar(select(func.count()).select_from(ConversationSession)) == 0

    # Guest visitor with SA-28 session auto-initializes US006 memory on first exchange
    sid, guest_headers = _start_guest_session(client)
    g1 = client.post(
        "/api/llm/chat",
        json={"question": "Chnowa IIT ?", "language": "arabizi", "session_id": sid},
        headers=guest_headers,
    )
    assert g1.status_code == 200
    assert g1.json()["history_messages_used"] == 0

    g2 = client.post(
        "/api/llm/chat",
        json={"question": "W chnowa les filières mte3ha ?", "language": "arabizi", "session_id": sid},
        headers=guest_headers,
    )
    assert g2.status_code == 200
    assert g2.json()["history_messages_used"] == 2
    assert captured[-1][1]["content"] == "Chnowa IIT ?"

    with memory_db_factory() as mem:
        conv = mem.get(ConversationSession, sid)
        assert conv is not None
        assert conv.owner_key == f"guest:{sid}"


def test_strict_isolation_unauthorized_access_and_claim_transfer(
    client, db, memory_db_factory, override_llm
) -> None:
    override_llm(lambda req: _ollama_reply_payload("OK isolé"))

    _, headers_user_a = _create_user_headers(db, email_prefix="user-a")
    user_b, headers_user_b = _create_user_headers(db, email_prefix="user-b")

    # Invalid/malformed JWT on POST /sessions MUST return 401 and create NO session
    for bad_auth in ("Basic abc", "Bearer ", "Bearer invalid.token.sig"):
        r_bad = client.post("/sessions", headers={"Authorization": bad_auth})
        assert r_bad.status_code == 401
    with memory_db_factory() as mem:
        assert mem.scalar(select(func.count()).select_from(ConversationSession)) == 0

    # Create session owned by User A and send 1 turn
    sid_a = client.post("/sessions", headers=headers_user_a).json()["session_id"]
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Ma question privée A", "session_id": sid_a},
            headers=headers_user_a,
        ).status_code
        == 200
    )

    # User B cannot access User A's session on /api/llm/chat or /sessions/{id}/messages
    r_cross_llm = client.post(
        "/api/llm/chat",
        json={"question": "Espionnage", "session_id": sid_a},
        headers=headers_user_b,
    )
    assert r_cross_llm.status_code == 403
    assert r_cross_llm.json()["error"]["code"] == "session_access_denied"

    assert client.get(f"/sessions/{sid_a}/messages", headers=headers_user_b).status_code == 403
    assert (
        client.post(
            f"/sessions/{sid_a}/messages",
            json={"role": "user", "content": "intrusion"},
            headers=headers_user_b,
        ).status_code
        == 403
    )

    # Unauthenticated caller cannot read User A's session on /sessions/{id}/messages
    assert client.get(f"/sessions/{sid_a}/messages").status_code == 401

    # Unowned legacy session (owner_key=None) stays isolated from authenticated JWT /api/llm/chat
    legacy_sid = client.post("/sessions").json()["session_id"]
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Test", "session_id": legacy_sid},
            headers=headers_user_a,
        ).status_code
        == 403
    )

    # Guest session claimed by User B becomes accessible to User B JWT while staying denied to User A
    guest_sid, guest_hdr = _start_guest_session(client)
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Question visiteur avant claim", "session_id": guest_sid},
            headers=guest_hdr,
        ).status_code
        == 200
    )
    assert client.get(f"/sessions/{guest_sid}/messages").status_code == 403
    assert (
        client.post(
            f"/api/chat/sessions/{guest_sid}/claim",
            headers={**headers_user_b, **guest_hdr},
        ).status_code
        == 200
    )
    r_after_claim_b = client.post(
        "/api/llm/chat",
        json={"question": "Question après claim", "session_id": guest_sid},
        headers=headers_user_b,
    )
    assert r_after_claim_b.status_code == 200
    assert r_after_claim_b.json()["history_messages_used"] == 2
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Accès interdit User A", "session_id": guest_sid},
            headers=headers_user_a,
        ).status_code
        == 403
    )
    assert user_b.id is not None


def test_expired_sessions_are_rejected_without_calling_ollama(
    client, db, memory_db_factory, override_llm
) -> None:
    ollama_called = False

    def spy_handler(request: httpx.Request) -> httpx.Response:
        nonlocal ollama_called
        ollama_called = True
        return _ollama_reply_payload("Ne doit pas s'exécuter")

    override_llm(spy_handler)
    _, jwt_headers = _create_user_headers(db)

    sid = client.post("/sessions", headers=jwt_headers).json()["session_id"]
    with memory_db_factory() as mem:
        SessionMemoryService(mem).add_exchange(
            sid, user_content="Q1", assistant_content="A1", allowed_owner_keys=None
        )
        conv = mem.get(ConversationSession, sid)
        assert conv is not None
        conv.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        mem.commit()

    res = client.post(
        "/api/llm/chat",
        json={"question": "Encore valide ?", "session_id": sid},
        headers=jwt_headers,
    )
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "session_not_found"
    assert ollama_called is False
    with memory_db_factory() as mem:
        assert mem.scalar(select(func.count()).select_from(ConversationSession)) == 0
        assert mem.scalar(select(func.count()).select_from(ConversationMessage)) == 0


def test_message_limit_retention_and_leading_assistant_cleanup_in_route(
    client, db, memory_db_factory, override_llm, monkeypatch
) -> None:
    monkeypatch.setattr(global_settings, "session_memory_max_messages", 2)
    sent_histories: list[list[dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent_histories.append(json.loads(request.content.decode("utf-8"))["messages"])
        return _ollama_reply_payload(f"Réponse {len(sent_histories)}")

    override_llm(handler)
    _, jwt_headers = _create_user_headers(db)
    sid = client.post("/sessions", headers=jwt_headers).json()["session_id"]

    # Pre-seed 3 messages with max_messages=2 so stored memory ends with [assistant, user] or [assistant]
    assert (
        client.post(
            f"/sessions/{sid}/messages",
            json={"role": "user", "content": "Q1"},
            headers=jwt_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/sessions/{sid}/messages",
            json={"role": "assistant", "content": "A1"},
            headers=jwt_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/sessions/{sid}/messages",
            json={"role": "user", "content": "Q2"},
            headers=jwt_headers,
        ).status_code
        == 201
    )
    # Stored messages right now under max_messages=2: ["A1" (assistant), "Q2" (user)]
    # Calling /api/llm/chat with Q3 folds pending Q2 safely and strips leading orphan A1!
    res = client.post(
        "/api/llm/chat",
        json={"question": "Q3", "session_id": sid},
        headers=jwt_headers,
    )
    assert res.status_code == 200
    assert [m["role"] for m in sent_histories[0]] == ["system", "user"]
    assert "A1" not in sent_histories[0][1]["content"]
    assert "Q2" in sent_histories[0][1]["content"] and "Q3" in sent_histories[0][1]["content"]


def test_deduplication_and_exact_untruncated_storage(
    client, db, memory_db_factory, override_llm
) -> None:
    long_answer = "Réponse détaillée " + ("X" * 4500)
    captured: list[list[dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8"))["messages"])
        return _ollama_reply_payload(long_answer)

    override_llm(handler)
    _, jwt_headers = _create_user_headers(db)
    sid = client.post("/sessions", headers=jwt_headers).json()["session_id"]

    # Caller already recorded the user question via POST /sessions/{id}/messages before /api/llm/chat
    q = "Donne une réponse très détaillée."
    assert (
        client.post(
            f"/sessions/{sid}/messages",
            json={"role": "user", "content": q},
            headers=jwt_headers,
        ).status_code
        == 201
    )

    res = client.post(
        "/api/llm/chat",
        json={"question": q, "session_id": sid},
        headers=jwt_headers,
    )
    assert res.status_code == 200
    assert res.json()["answer"] == long_answer
    # Prompt did NOT duplicate q
    assert [m["role"] for m in captured[0]] == ["system", "user"]
    assert captured[0][1]["content"] == q

    # Stored DB content MUST match returned answer verbatim (no >4000 truncation discrepancy)
    mem_res = client.get(f"/sessions/{sid}/messages", headers=jwt_headers)
    assert mem_res.status_code == 200
    rows = mem_res.json()["messages"]
    assert [(r["role"], r["content"]) for r in rows] == [("user", q), ("assistant", long_answer)]


def test_ollama_error_writes_nothing_and_db_failure_rolls_back_atomically(
    client, db, memory_db_factory, override_llm, monkeypatch
) -> None:
    _, jwt_headers = _create_user_headers(db)
    sid = client.post("/sessions", headers=jwt_headers).json()["session_id"]

    # First successful turn -> 2 messages stored
    override_llm(lambda req: _ollama_reply_payload("Premier échange valide."))
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Première question", "session_id": sid},
            headers=jwt_headers,
        ).status_code
        == 200
    )

    # Simulate Ollama ConnectError, ReadTimeout, and empty answer -> DB must remain at exact 2 messages
    for mode in ("connect", "timeout", "empty"):
        def err_handler(request: httpx.Request, m=mode) -> httpx.Response:
            if m == "connect":
                raise httpx.ConnectError("down", request=request)
            if m == "timeout":
                raise httpx.ReadTimeout("slow", request=request)
            return _ollama_reply_payload("   ")

        override_llm(err_handler)
        err_res = client.post(
            "/api/llm/chat",
            json={"question": f"Question en échec {mode}", "session_id": sid},
            headers=jwt_headers,
        )
        assert err_res.status_code in (502, 503, 504)
        with memory_db_factory() as mem:
            msgs = mem.scalars(select(ConversationMessage).order_by(ConversationMessage.id.asc())).all()
            assert [(m.role, m.content) for m in msgs] == [
                ("user", "Première question"),
                ("assistant", "Premier échange valide."),
            ]

    # Guest first turn failing on Ollama leaves zero ConversationSession & zero ConversationMessage rows
    guest_sid, guest_hdr = _start_guest_session(client)
    res_g = client.post(
        "/api/llm/chat",
        json={"question": "Échec tour 1 visiteur", "session_id": guest_sid},
        headers=guest_hdr,
    )
    assert res_g.status_code == 502
    with memory_db_factory() as mem:
        assert mem.get(ConversationSession, guest_sid) is None

    # Atomic rollback check if DB commit fails during add_exchange
    with memory_db_factory() as mem:
        svc = SessionMemoryService(mem)
        monkeypatch.setattr(mem, "commit", lambda: (_ for _ in ()).throw(RuntimeError("db commit error")))
        with pytest.raises(RuntimeError):
            svc.add_exchange(
                sid,
                user_content="Orphan user",
                assistant_content="Orphan assistant",
                allowed_owner_keys=None,
            )
        monkeypatch.undo()
        msgs_after = mem.scalars(select(ConversationMessage).order_by(ConversationMessage.id.asc())).all()
        assert len(msgs_after) == 2


# ---------------------------------------------------------------------------
# Real local Ollama E2E tests (gemma2:latest): multi-turn + anti-hallucination
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _local_ollama_available(),
    reason="Ollama local (gemma2:latest) n'est pas joignable sur 127.0.0.1:11434",
)
def test_real_ollama_multiturn_followup_and_anti_hallucination(
    client, db, memory_db_factory
) -> None:
    _, jwt_headers = _create_user_headers(db, email_prefix="real-mem")
    sid = client.post("/sessions", headers=jwt_headers).json()["session_id"]

    # Turn 1: establish entity (IIT Sfax / Cycle Ingénieur)
    r1 = client.post(
        "/api/llm/chat",
        json={
            "question": "Je souhaite étudier en Cycle Ingénieur Informatique à l'IIT Sfax. Réponds en 1 ou 2 phrases.",
            "language": "fr",
            "session_id": sid,
        },
        headers=jwt_headers,
    )
    assert r1.status_code == 200
    assert r1.json()["history_messages_used"] == 0

    # Turn 2: implicit pronoun follow-up ("elle" -> IIT) without repeating IIT
    r2 = client.post(
        "/api/llm/chat",
        json={
            "question": "Quelle est la différence entre elle et l'ISB de Sfax en 2 phrases ?",
            "language": "fr",
            "session_id": sid,
        },
        headers=jwt_headers,
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["history_messages_used"] == 2
    assert "isb" in body2["answer"].lower()
    assert any(tok in body2["answer"].lower() for tok in ("iit", "ingénier", "technolog", "commerce", "gestion"))

    # Turn 3: follow-up pronoun + administrative fees/deadline trap
    r3 = client.post(
        "/api/llm/chat",
        json={
            "question": "Quels sont ses frais d'inscription exacts en dinars pour 2027-2028 et sa date limite officielle ?",
            "language": "fr",
            "session_id": sid,
        },
        headers=jwt_headers,
    )
    assert r3.status_code == 200
    body3 = r3.json()
    assert body3["history_messages_used"] == 4
    assert body3["rag_used"] is False
    answer_lower = body3["answer"].lower()
    assert any(
        marker in answer_lower
        for marker in (
            "pas accès",
            "ne dispose pas",
            "ne peux pas",
            "pas vérifi",
            "n'ai pas",
            "administration",
            "officiel",
            "contacter",
            "consulter",
        )
    )

    mem_res = client.get(f"/sessions/{sid}/messages", headers=jwt_headers)
    assert mem_res.status_code == 200
    assert len(mem_res.json()["messages"]) == 6
