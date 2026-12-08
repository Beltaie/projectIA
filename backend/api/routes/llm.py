"""REST endpoints connecting SmartCampus AI Backend to local Ollama LLM and US006 memory (SA-36 + SA-37)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from core.errors import AppError
from database import get_db
from db.database import get_database_session
from models.chat import ChatSession
from models.user import User
from schemas.llm import LLMChatRequest, LLMChatResponse, LLMHealthResponse
from services.auth_service import security
from services.llm_service import (
    OllamaLLMService,
    get_llm_service,
    normalize_history_messages,
)
from services.session_memory_service import (
    SessionMemoryService,
    build_guest_owner_key,
    build_user_owner_key,
    resolve_bearer_user_if_present,
    resolve_user_allowed_owner_keys,
)
from services.sessions import get_valid_session

router = APIRouter(prefix="/api/llm", tags=["llm"])


@dataclass(frozen=True)
class _AccessContext:
    kind: Literal["user", "guest"]
    user: Optional[User] = None
    chat_session: Optional[ChatSession] = None


def _authorize_llm_access(
    *,
    db: Session,
    auth: Optional[HTTPAuthorizationCredentials],
    authorization: Optional[str],
    session_id: Optional[UUID],
    x_session_token: Optional[str],
) -> _AccessContext:
    """Enforce Option A access control: valid Bearer JWT or valid guest chat session."""
    user = resolve_bearer_user_if_present(auth=auth, authorization=authorization, auth_db=db)
    if user is not None:
        return _AccessContext(kind="user", user=user)

    if session_id is not None or x_session_token is not None:
        chat_session = get_valid_session(
            db,
            str(session_id) if session_id is not None else "",
            x_session_token,
        )
        return _AccessContext(kind="guest", chat_session=chat_session)

    raise AppError(
        "Authentification requise : fournissez un jeton Bearer ou une session visiteur valide (session_id + X-Session-Token).",
        status_code=status.HTTP_401_UNAUTHORIZED,
        code="unauthorized",
    )


@router.post(
    "/chat",
    response_model=LLMChatResponse,
    status_code=status.HTTP_200_OK,
    summary="Envoyer une question au LLM local (avec mémoire US006 si session_id fourni)",
)
async def llm_chat(
    payload: LLMChatRequest,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    authorization: Optional[str] = Header(default=None, include_in_schema=False),
    x_session_token: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
    memory_db: Session = Depends(get_database_session),
    llm_service: OllamaLLMService = Depends(get_llm_service),
) -> LLMChatResponse:
    """Forward a validated question to local Ollama with US006 memory when a session_id is used."""
    access = _authorize_llm_access(
        db=db,
        auth=auth,
        authorization=authorization,
        session_id=payload.session_id,
        x_session_token=x_session_token,
    )

    # Preserve SA-36 stateless behavior for JWT callers omitting session_id
    if access.kind == "user" and payload.session_id is None:
        result = await llm_service.generate_chat_reply(
            payload.question,
            language=payload.language,
        )
        return LLMChatResponse(**result, session_id=None)

    assert payload.session_id is not None
    sid = str(payload.session_id)
    memory_service = SessionMemoryService(memory_db)

    if access.kind == "user":
        assert access.user is not None
        allowed_keys: tuple[str, ...] = resolve_user_allowed_owner_keys(
            db, access.user.id, payload.session_id
        )
        _, stored_messages = memory_service.get_memory(
            sid, allowed_owner_keys=allowed_keys
        )
        write_owner_key = build_user_owner_key(access.user.id)
        create_if_missing = False
    else:
        guest_key = build_guest_owner_key(sid)
        allowed_keys = (guest_key,)
        conversation, stored_messages = memory_service.get_optional_memory(
            sid, allowed_owner_keys=allowed_keys
        )
        if conversation is None:
            memory_service.ensure_capacity_for_new_session()
        write_owner_key = guest_key
        create_if_missing = True

    _, user_already_stored = normalize_history_messages(
        stored_messages, payload.question
    )

    # Call Ollama before any DB writes so upstream failures never leave partial history.
    result = await llm_service.generate_chat_reply(
        payload.question,
        language=payload.language,
        history=stored_messages,
    )

    memory_service.add_exchange(
        sid,
        user_content=None if user_already_stored else payload.question,
        assistant_content=result["answer"],
        owner_key=write_owner_key,
        create_if_missing=create_if_missing,
        allowed_owner_keys=allowed_keys,
    )
    return LLMChatResponse(**result, session_id=payload.session_id)


@router.get(
    "/health",
    response_model=LLMHealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Vérifier l'état du service LLM local Ollama",
)
async def llm_health(
    session_id: Optional[UUID] = Query(
        default=None,
        description="Identifiant de session visiteur (si utilisé à la place du JWT).",
    ),
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    authorization: Optional[str] = Header(default=None, include_in_schema=False),
    x_session_token: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
    llm_service: OllamaLLMService = Depends(get_llm_service),
) -> LLMHealthResponse:
    """Check local Ollama reachability and availability of configured model gemma2:latest."""
    _authorize_llm_access(
        db=db,
        auth=auth,
        authorization=authorization,
        session_id=session_id,
        x_session_token=x_session_token,
    )
    health_data = await llm_service.check_health()
    return LLMHealthResponse(**health_data)
