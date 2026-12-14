"""API integration tests for SA-36 REST endpoints (/api/llm/chat and /api/llm/health)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config.settings import Settings
from db.database import get_database_session
from db.models import Base as MemoryBase
from main import app
from models.chat import ChatMessage, ChatSession
from models.user import User
from services.auth_service import create_access_token, hash_password
from services.llm_service import OllamaLLMService, get_llm_service


@pytest.fixture(autouse=True)
def override_memory_db():
    mem_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    MemoryBase.metadata.create_all(bind=mem_engine)
    mem_factory = sessionmaker(
        bind=mem_engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def _override_mem_db():
        with mem_factory() as db_session:
            yield db_session

    previous = app.dependency_overrides.get(get_database_session)
    app.dependency_overrides[get_database_session] = _override_mem_db
    try:
        yield mem_factory
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_database_session, None)
        else:
            app.dependency_overrides[get_database_session] = previous
        mem_engine.dispose()


def _make_settings(**overrides) -> Settings:
    defaults = {
        "llm_provider": "ollama",
        "ollama_base_url": "http://127.0.0.1:11434",
        "llm_model": "gemma2:latest",
        "llm_temperature": 0.2,
        "llm_num_ctx": 4096,
        "llm_num_predict": 1024,
        "llm_timeout_seconds": 30.0,
        "llm_keep_alive": "10m",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _create_jwt_headers(db, *, expires_in_seconds: int = 3600) -> dict[str, str]:
    user = User(
        email=f"sa36-{uuid4().hex[:10]}@iit.tn",
        password_hash=hash_password("SmartCampus2026!"),
        role="CANDIDAT",
        first_name="Nour",
        last_name="Trabelsi",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.role, expires_in_seconds=expires_in_seconds)
    return {"Authorization": f"Bearer {token}"}


def _start_guest_session(client) -> tuple[str, dict[str, str]]:
    res = client.post("/api/chat/sessions")
    assert res.status_code == 201
    data = res.json()
    return data["session_id"], {"X-Session-Token": data["session_token"]}


@pytest.fixture
def override_llm():
    previous = app.dependency_overrides.get(get_llm_service)

    def _install(handler) -> None:
        transport = httpx.MockTransport(handler)
        app.dependency_overrides[get_llm_service] = lambda: OllamaLLMService(
            settings=_make_settings(),
            transport=transport,
        )

    yield _install

    if previous is None:
        app.dependency_overrides.pop(get_llm_service, None)
    else:
        app.dependency_overrides[get_llm_service] = previous


def test_llm_endpoints_reject_missing_and_invalid_credentials(client, db, override_llm) -> None:
    called = False

    def should_not_be_called(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    override_llm(should_not_be_called)

    # 1. Missing both JWT and guest session
    r_chat_noauth = client.post("/api/llm/chat", json={"question": "Bonjour"})
    assert r_chat_noauth.status_code == 401
    assert r_chat_noauth.json()["error"]["code"] == "unauthorized"

    r_health_noauth = client.get("/api/llm/health")
    assert r_health_noauth.status_code == 401
    assert r_health_noauth.json()["error"]["code"] == "unauthorized"

    # 2. Malformed Authorization headers
    for bad_header in ("Basic dXNlcjpwYXNz", "Bearer ", "Bearer invalid.jwt.token"):
        r_bad = client.post(
            "/api/llm/chat",
            json={"question": "Bonjour"},
            headers={"Authorization": bad_header},
        )
        assert r_bad.status_code == 401

        r_health_bad = client.get("/api/llm/health", headers={"Authorization": bad_header})
        assert r_health_bad.status_code == 401

    # 3. Expired JWT
    expired_headers = _create_jwt_headers(db, expires_in_seconds=-60)
    r_expired = client.post("/api/llm/chat", json={"question": "Bonjour"}, headers=expired_headers)
    assert r_expired.status_code == 401
    assert r_expired.json()["error"]["code"] == "token_expired"

    # 4. Guest session missing token or wrong token or missing session_id
    sid, valid_guest_headers = _start_guest_session(client)
    assert (
        client.post("/api/llm/chat", json={"question": "Bonjour", "session_id": sid}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Bonjour", "session_id": sid},
            headers={"X-Session-Token": "wrong-token"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/llm/chat",
            json={"question": "Bonjour"},
            headers=valid_guest_headers,
        ).status_code
        == 403
    )
    assert client.get(f"/api/llm/health?session_id={sid}").status_code == 403

    # 5. Invalid JWT must NOT silently fall back even if valid guest headers exist
    r_invalid_jwt_plus_guest = client.post(
        "/api/llm/chat",
        json={"question": "Bonjour", "session_id": sid},
        headers={"Authorization": "Bearer forged.token.value", **valid_guest_headers},
    )
    assert r_invalid_jwt_plus_guest.status_code == 401

    assert called is False


def test_llm_chat_with_valid_jwt_succeeds_without_db_persistence(client, db, override_llm) -> None:
    jwt_headers = _create_jwt_headers(db)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "gemma2:latest"
        assert body["stream"] is False
        return httpx.Response(
            200,
            json={
                "model": "gemma2:latest",
                "message": {"role": "assistant", "content": "L'IIT est située à Sfax."},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 30,
                "eval_count": 12,
                "prompt_eval_duration": 200_000_000,
                "eval_duration": 600_000_000,
            },
        )

    override_llm(handler)
    response = client.post(
        "/api/llm/chat",
        json={"question": "Où se trouve l'IIT ?", "language": "fr"},
        headers=jwt_headers,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["answer"] == "L'IIT est située à Sfax."
    assert payload["model"] == "gemma2:latest"
    assert payload["provider"] == "ollama"
    assert payload["rag_used"] is False
    assert payload["session_id"] is None
    assert payload["prompt_tokens"] == 30
    assert payload["completion_tokens"] == 12
    assert payload["total_tokens"] == 42
    assert payload["tokens_per_second"] == 20.0
    assert payload["latency_seconds"] >= 0.0

    # Strictly stateless: zero messages written in ChatMessage
    total_msgs = db.scalar(select(func.count()).select_from(ChatMessage))
    assert total_msgs == 0


def test_llm_chat_and_health_with_valid_guest_session_is_stateless(client, db, override_llm) -> None:
    sid, guest_headers = _start_guest_session(client)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "gemma2:latest"}]})
        return httpx.Response(
            200,
            json={
                "model": "gemma2:latest",
                "message": {"role": "assistant", "content": "Marhba! Voici les filières."},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 25,
                "eval_count": 10,
                "prompt_eval_duration": 100_000_000,
                "eval_duration": 500_000_000,
            },
        )

    override_llm(handler)

    health_res = client.get(f"/api/llm/health?session_id={sid}", headers=guest_headers)
    assert health_res.status_code == 200
    assert health_res.json() == {
        "status": "ok",
        "provider": "ollama",
        "model": "gemma2:latest",
        "ollama_reachable": True,
        "model_available": True,
    }

    chat_res = client.post(
        "/api/llm/chat",
        json={"question": "Chnowa el filières fi IIT ?", "language": "arabizi", "session_id": sid},
        headers=guest_headers,
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert body["session_id"] == sid
    assert body["rag_used"] is False
    assert body["answer"] == "Marhba! Voici les filières."

    # Verify session message list stays empty (POST /api/llm/chat is stateless)
    list_res = client.get(f"/api/chat/sessions/{sid}/messages", headers=guest_headers)
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 0
    assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_llm_chat_rejects_expired_guest_session(client, db, override_llm) -> None:
    override_llm(lambda req: httpx.Response(200, json={}))
    sid, guest_headers = _start_guest_session(client)
    session_row = db.get(ChatSession, UUID(sid))
    assert session_row is not None
    session_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.commit()

    res = client.post(
        "/api/llm/chat",
        json={"question": "Bonjour", "session_id": sid},
        headers=guest_headers,
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "invalid_session"


def test_llm_chat_request_validation_errors(client, db, override_llm) -> None:
    override_llm(lambda req: httpx.Response(200, json={}))
    jwt_headers = _create_jwt_headers(db)

    bad_payloads = [
        {"question": ""},
        {"question": "   "},
        {},
        {"question": "Bonjour", "language": "english"},
        {"question": "Bonjour", "extra": 123},
        {"question": "Bonjour", "session_id": "not-a-uuid"},
    ]
    for payload in bad_payloads:
        res = client.post("/api/llm/chat", json=payload, headers=jwt_headers)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    ("exc_or_resp", "expected_status", "expected_code"),
    [
        (httpx.ConnectError("refused"), 503, "llm_unavailable"),
        (httpx.ReadTimeout("timeout"), 504, "llm_timeout"),
        (httpx.Response(404, json={"error": "model 'gemma2:latest' not found"}), 503, "llm_model_not_found"),
        (httpx.Response(200, json={"message": {"role": "assistant", "content": ""}}), 502, "llm_invalid_response"),
        (RuntimeError("internal secret path c:\\secret"), 500, "llm_internal_error"),
    ],
)
def test_llm_chat_propagates_controlled_errors_without_stacktrace(
    client, db, override_llm, exc_or_resp, expected_status: int, expected_code: str
) -> None:
    jwt_headers = _create_jwt_headers(db)

    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(exc_or_resp, Exception):
            if isinstance(exc_or_resp, (httpx.ConnectError, httpx.ReadTimeout)):
                raise type(exc_or_resp)("err", request=request)
            raise exc_or_resp
        return exc_or_resp

    override_llm(handler)
    res = client.post("/api/llm/chat", json={"question": "Test erreur"}, headers=jwt_headers)
    assert res.status_code == expected_status
    err = res.json()["error"]
    assert err["code"] == expected_code
    assert "c:\\secret" not in res.text
    assert "Traceback" not in res.text


def test_llm_health_propagates_errors_with_valid_auth(client, db, override_llm) -> None:
    jwt_headers = _create_jwt_headers(db)

    override_llm(lambda req: httpx.Response(200, json={"models": [{"name": "other:latest"}]}))
    r_missing = client.get("/api/llm/health", headers=jwt_headers)
    assert r_missing.status_code == 503
    assert r_missing.json()["error"]["code"] == "llm_model_not_found"

    def down_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=req)

    override_llm(down_handler)
    r_down = client.get("/api/llm/health", headers=jwt_headers)
    assert r_down.status_code == 503
    assert r_down.json()["error"]["code"] == "llm_unavailable"


def test_llm_cors_preflight_allows_configured_frontend_origin(client) -> None:
    res = client.options(
        "/api/llm/chat",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-session-token",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "http://localhost:3000"
