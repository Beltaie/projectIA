from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from database import get_db
from db.database import get_database_session
from schemas.session_memory import (
    MessageCreate,
    MessageResponse,
    SessionCreatedResponse,
    SessionMemoryResponse,
)
from services.auth_service import security
from services.session_memory_service import (
    SessionMemoryService,
    build_guest_owner_key,
    build_user_owner_key,
    resolve_bearer_user_if_present,
    resolve_user_allowed_owner_keys,
)
from services.sessions import get_valid_session

router = APIRouter(prefix="/sessions", tags=["Session memory"])


def _resolve_optional_authenticated_owner_keys(
    *,
    session_id: UUID,
    auth: Optional[HTTPAuthorizationCredentials],
    authorization: Optional[str],
    x_session_token: Optional[str],
    auth_db: Session,
) -> tuple[Optional[str], ...]:
    """Validate provided credentials (never downgrading bad JWT) or allow unowned legacy access."""
    user = resolve_bearer_user_if_present(
        auth=auth, authorization=authorization, auth_db=auth_db
    )
    if user is not None:
        return resolve_user_allowed_owner_keys(auth_db, user.id, session_id)

    if x_session_token is not None:
        get_valid_session(auth_db, str(session_id), x_session_token)
        return (build_guest_owner_key(session_id),)

    return (None,)


@router.post("", response_model=SessionCreatedResponse, status_code=201)
def create_session(
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    authorization: Optional[str] = Header(default=None, include_in_schema=False),
    auth_db: Session = Depends(get_db),
    db_session: Session = Depends(get_database_session),
) -> SessionCreatedResponse:
    user = resolve_bearer_user_if_present(
        auth=auth, authorization=authorization, auth_db=auth_db
    )
    owner_key = build_user_owner_key(user.id) if user is not None else None

    conversation = SessionMemoryService(db_session).create_session(owner_key=owner_key)
    return SessionCreatedResponse(
        session_id=UUID(conversation.id),
        expires_at=conversation.expires_at,
    )


@router.post(
    "/{session_id}/messages",
    response_model=MessageResponse,
    status_code=201,
)
def add_message(
    session_id: UUID,
    message_data: MessageCreate,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    authorization: Optional[str] = Header(default=None, include_in_schema=False),
    x_session_token: Optional[str] = Header(default=None),
    auth_db: Session = Depends(get_db),
    db_session: Session = Depends(get_database_session),
) -> MessageResponse:
    allowed_keys = _resolve_optional_authenticated_owner_keys(
        session_id=session_id,
        auth=auth,
        authorization=authorization,
        x_session_token=x_session_token,
        auth_db=auth_db,
    )
    message = SessionMemoryService(db_session).add_message(
        str(session_id),
        message_data,
        allowed_owner_keys=allowed_keys,
    )
    return MessageResponse.model_validate(message)


@router.get("/{session_id}/messages", response_model=SessionMemoryResponse)
def get_session_memory(
    session_id: UUID,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    authorization: Optional[str] = Header(default=None, include_in_schema=False),
    x_session_token: Optional[str] = Header(default=None),
    auth_db: Session = Depends(get_db),
    db_session: Session = Depends(get_database_session),
) -> SessionMemoryResponse:
    allowed_keys = _resolve_optional_authenticated_owner_keys(
        session_id=session_id,
        auth=auth,
        authorization=authorization,
        x_session_token=x_session_token,
        auth_db=auth_db,
    )
    conversation, messages = SessionMemoryService(db_session).get_memory(
        str(session_id),
        allowed_owner_keys=allowed_keys,
    )
    return SessionMemoryResponse(
        session_id=UUID(conversation.id),
        expires_at=conversation.expires_at,
        messages=messages,
    )
