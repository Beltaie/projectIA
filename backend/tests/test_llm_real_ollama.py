"""Real local Ollama integration checks for SA-36 (/api/llm/health and /api/llm/chat)."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config.settings import settings
from db.database import get_database_session
from db.models import Base as MemoryBase
from main import app
from models.chat import ChatMessage
from models.user import User
from services.auth_service import create_access_token, hash_password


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


def _local_ollama_available() -> bool:
    try:
        resp = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=2.0)
        if resp.status_code != 200:
            return False
        models = resp.json().get("models", [])
        names = [str(m.get("name") or m.get("model") or "") for m in models if isinstance(m, dict)]
        return any(name == settings.llm_model for name in names)
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _local_ollama_available(),
    reason="Ollama local (gemma2:latest) n'est pas joignable sur 127.0.0.1:11434",
)


def _make_jwt_headers(db) -> dict[str, str]:
    user = User(
        email=f"sa36-real-{uuid4().hex[:10]}@iit.tn",
        password_hash=hash_password("SmartCampus2026!"),
        role="CANDIDAT",
        first_name="Youssef",
        last_name="Kammoun",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.role)
    return {"Authorization": f"Bearer {token}"}


def test_real_ollama_health_and_french_jwt_chat(client, db) -> None:
    headers = _make_jwt_headers(db)

    health_res = client.get("/api/llm/health", headers=headers)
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
        json={
            "question": "Présente brièvement l'IIT Sfax et la différence générale avec une école de commerce comme l'ISB en 2 phrases.",
            "language": "fr",
        },
        headers=headers,
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert len(body["answer"]) > 15
    assert body["model"] == "gemma2:latest"
    assert body["provider"] == "ollama"
    assert body["rag_used"] is False
    assert body["latency_seconds"] > 0
    assert body["completion_tokens"] is not None and body["completion_tokens"] > 0
    assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_real_ollama_arabizi_guest_session_chat_stateless(client, db) -> None:
    session_res = client.post("/api/chat/sessions")
    assert session_res.status_code == 201
    sid = session_res.json()["session_id"]
    guest_headers = {"X-Session-Token": session_res.json()["session_token"]}

    chat_res = client.post(
        "/api/llm/chat",
        json={
            "question": "Marhba, chnowa najem na9ra fi IIT Sfax ? Jawebni b'ikhtisar.",
            "language": "arabizi",
            "session_id": sid,
        },
        headers=guest_headers,
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert len(body["answer"]) > 10
    assert body["model"] == "gemma2:latest"
    assert body["provider"] == "ollama"
    assert body["rag_used"] is False
    assert body["session_id"] == sid
    assert body["latency_seconds"] > 0

    # Strictly stateless: DB chat_messages remains empty
    assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0
