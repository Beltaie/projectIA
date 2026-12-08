from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Optional
from uuid import uuid4

from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette import status

from config.settings import settings
from core.errors import AppError
from db.models import ConversationMessage, ConversationSession
from models.chat import ChatSession
from schemas.session_memory import MessageCreate

if TYPE_CHECKING:
    from models.user import User


def resolve_bearer_user_if_present(
    *,
    auth: Optional[HTTPAuthorizationCredentials],
    authorization: Optional[str],
    auth_db: Session,
) -> Optional["User"]:
    """Validate Bearer JWT strictly when Authorization header is supplied; raise 401 on malformed/invalid tokens."""
    if authorization is None:
        return None
    if auth is None:
        raise AppError(
            "En-tête Authorization invalide : un jeton Bearer valide est requis.",
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="unauthorized",
        )
    from services.auth_service import get_current_user

    return get_current_user(auth, auth_db)


def build_user_owner_key(user_id: object) -> str:
    return f"user:{user_id}"


def build_guest_owner_key(session_id: object) -> str:
    return f"guest:{session_id}"


def resolve_user_allowed_owner_keys(
    auth_db: Session,
    user_id: object,
    session_id: object,
) -> tuple[str, ...]:
    """Return allowed ConversationSession owner keys for an authenticated JWT user."""
    keys: list[str] = [build_user_owner_key(user_id)]
    try:
        from uuid import UUID

        sid_uuid = session_id if isinstance(session_id, UUID) else UUID(str(session_id))
        chat_session = auth_db.get(ChatSession, sid_uuid)
        if chat_session is not None and chat_session.user_id == user_id:
            keys.append(build_guest_owner_key(sid_uuid))
    except (ValueError, TypeError):
        pass
    return tuple(keys)


class SessionMemoryService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def _assert_new_session_capacity(self, current_time: datetime) -> None:
        active_sessions = self.db_session.scalar(
            select(func.count())
            .select_from(ConversationSession)
            .where(ConversationSession.expires_at > current_time)
        )
        if (
            active_sessions is not None
            and active_sessions >= settings.session_memory_max_sessions
        ):
            raise AppError(
                "The maximum number of active sessions has been reached.",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="session_limit_reached",
            )

    def ensure_capacity_for_new_session(self, now: datetime | None = None) -> None:
        current_time = now or datetime.now(timezone.utc)
        self.purge_expired_sessions(current_time)
        self._assert_new_session_capacity(current_time)

    def create_session(
        self,
        *,
        owner_key: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> ConversationSession:
        now = datetime.now(timezone.utc)
        self.ensure_capacity_for_new_session(now)

        conversation = ConversationSession(
            id=session_id or str(uuid4()),
            owner_key=owner_key,
            created_at=now,
            expires_at=now
            + timedelta(seconds=settings.session_memory_ttl_seconds),
        )
        self.db_session.add(conversation)
        self.db_session.commit()
        return conversation

    def _enforce_retention_limit(self, session_id: str) -> None:
        excess_message_ids = self.db_session.scalars(
            select(ConversationMessage.id)
            .where(ConversationMessage.session_id == session_id)
            .order_by(
                ConversationMessage.created_at.desc(),
                ConversationMessage.id.desc(),
            )
            .offset(settings.session_memory_max_messages)
        ).all()
        if excess_message_ids:
            self.db_session.execute(
                delete(ConversationMessage).where(
                    ConversationMessage.id.in_(excess_message_ids)
                )
            )

    @staticmethod
    def _verify_ownership(
        conversation: ConversationSession,
        allowed_owner_keys: Optional[Sequence[Optional[str]]],
    ) -> None:
        if allowed_owner_keys is None:
            return
        if conversation.owner_key in allowed_owner_keys:
            return
        if (
            allowed_owner_keys == (None,)
            and conversation.owner_key is not None
            and conversation.owner_key.startswith("user:")
        ):
            raise AppError(
                "Authentification requise pour accéder à cette session.",
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="unauthorized",
            )
        raise AppError(
            "Accès refusé à cette session conversationnelle.",
            status_code=status.HTTP_403_FORBIDDEN,
            code="session_access_denied",
        )

    def add_message(
        self,
        session_id: str,
        message_data: MessageCreate,
        *,
        allowed_owner_keys: Optional[Sequence[Optional[str]]] = None,
    ) -> ConversationMessage:
        now = datetime.now(timezone.utc)
        self.purge_expired_sessions(now)
        conversation = self._get_active_session(session_id, now)
        self._verify_ownership(conversation, allowed_owner_keys)

        message = ConversationMessage(
            session_id=conversation.id,
            role=message_data.role,
            content=message_data.content,
            created_at=now,
        )
        self.db_session.add(message)
        self.db_session.flush()
        conversation.expires_at = now + timedelta(
            seconds=settings.session_memory_ttl_seconds
        )
        self._enforce_retention_limit(conversation.id)

        self.db_session.commit()
        self.db_session.refresh(message)
        return message

    def _fetch_ordered_messages(self, session_id: str) -> list[ConversationMessage]:
        return list(
            self.db_session.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.session_id == session_id)
                .order_by(
                    ConversationMessage.created_at.asc(),
                    ConversationMessage.id.asc(),
                )
            ).all()
        )

    def get_memory(
        self,
        session_id: str,
        *,
        allowed_owner_keys: Optional[Sequence[Optional[str]]] = None,
    ) -> tuple[ConversationSession, list[ConversationMessage]]:
        now = datetime.now(timezone.utc)
        self.purge_expired_sessions(now)
        conversation = self._get_active_session(session_id, now)
        self._verify_ownership(conversation, allowed_owner_keys)
        return conversation, self._fetch_ordered_messages(conversation.id)

    def get_optional_memory(
        self,
        session_id: str,
        *,
        allowed_owner_keys: Sequence[Optional[str]],
    ) -> tuple[Optional[ConversationSession], list[ConversationMessage]]:
        """Read memory if session exists & is active; return (None, []) when not created yet."""
        now = datetime.now(timezone.utc)
        self.purge_expired_sessions(now)
        conversation = self.db_session.scalar(
            select(ConversationSession).where(
                ConversationSession.id == session_id,
                ConversationSession.expires_at > now,
            )
        )
        if conversation is None:
            return None, []
        self._verify_ownership(conversation, allowed_owner_keys)
        return conversation, self._fetch_ordered_messages(conversation.id)

    def add_exchange(
        self,
        session_id: str,
        *,
        user_content: Optional[str],
        assistant_content: str,
        owner_key: Optional[str] = None,
        create_if_missing: bool = False,
        allowed_owner_keys: Optional[Sequence[Optional[str]]] = None,
    ) -> tuple[ConversationSession, list[ConversationMessage]]:
        """Atomically persist user+assistant turn (verbatim) and enforce TTL & 20-message cap."""
        now = datetime.now(timezone.utc)
        self.purge_expired_sessions(now)

        try:
            conversation = self.db_session.scalar(
                select(ConversationSession).where(
                    ConversationSession.id == session_id,
                    ConversationSession.expires_at > now,
                )
            )
            if conversation is None:
                if not create_if_missing:
                    raise AppError(
                        "Session not found or expired.",
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="session_not_found",
                    )
                self._assert_new_session_capacity(now)
                conversation = ConversationSession(
                    id=session_id,
                    owner_key=owner_key,
                    created_at=now,
                    expires_at=now
                    + timedelta(seconds=settings.session_memory_ttl_seconds),
                )
                self.db_session.add(conversation)
                self.db_session.flush()
            else:
                self._verify_ownership(conversation, allowed_owner_keys)

            created_messages: list[ConversationMessage] = []
            if user_content is not None:
                user_msg = ConversationMessage(
                    session_id=conversation.id,
                    role="user",
                    content=user_content,
                    created_at=now,
                )
                self.db_session.add(user_msg)
                self.db_session.flush()
                created_messages.append(user_msg)

            assistant_msg = ConversationMessage(
                session_id=conversation.id,
                role="assistant",
                content=assistant_content,
                created_at=now + timedelta(microseconds=1),
            )
            self.db_session.add(assistant_msg)
            self.db_session.flush()
            created_messages.append(assistant_msg)

            conversation.expires_at = now + timedelta(
                seconds=settings.session_memory_ttl_seconds
            )
            self._enforce_retention_limit(conversation.id)

            self.db_session.commit()
            for msg in created_messages:
                self.db_session.refresh(msg)
            return conversation, created_messages
        except Exception:
            self.db_session.rollback()
            raise

    def purge_expired_sessions(self, now: datetime | None = None) -> int:
        current_time = now or datetime.now(timezone.utc)
        expired_session_ids = self.db_session.scalars(
            select(ConversationSession.id).where(
                ConversationSession.expires_at <= current_time
            )
        ).all()
        if not expired_session_ids:
            return 0

        self.db_session.execute(
            delete(ConversationMessage).where(
                ConversationMessage.session_id.in_(expired_session_ids)
            )
        )
        self.db_session.execute(
            delete(ConversationSession).where(
                ConversationSession.id.in_(expired_session_ids)
            )
        )
        self.db_session.commit()
        return len(expired_session_ids)

    def _get_active_session(
        self,
        session_id: str,
        now: datetime,
    ) -> ConversationSession:
        conversation = self.db_session.scalar(
            select(ConversationSession).where(
                ConversationSession.id == session_id,
                ConversationSession.expires_at > now,
            )
        )
        if conversation is None:
            raise AppError(
                "Session not found or expired.",
                status_code=status.HTTP_404_NOT_FOUND,
                code="session_not_found",
            )
        return conversation
