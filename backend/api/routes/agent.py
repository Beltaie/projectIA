"""Routes de l'agent IA (SA-62, SA-63, SA-65, SA-66, SA-67)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from schemas.agent import (
    AgentAskRequest,
    AgentAskResponse,
    AgentConfirmRequest,
    AgentToolConfigBulkUpdate,
    AgentToolConfigOut,
)
from services.agent_config_service import list_tool_configs, update_tool_configs
from services.agent_guard_service import resolve_pending_confirmation
from services.agent_service import orchestrate_agent_turn
from services.auth_service import get_current_user, require_roles, security
from services.session_memory_service import resolve_bearer_user_if_present

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/ask", response_model=AgentAskResponse)
async def agent_ask(
    payload: AgentAskRequest,
    request: Request,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    authorization: Optional[str] = Header(default=None),
    x_session_token: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Point d'entrée conversationnel de l'agent (invités et utilisateurs connectés)."""
    actor_user: Optional[User] = resolve_bearer_user_if_present(
        auth=auth,
        authorization=authorization,
        auth_db=db,
    )
    actor_role = actor_user.role if actor_user is not None else "INVITE"
    guest_session = payload.session_id or x_session_token
    if actor_user is not None:
        session_key = f"user:{actor_user.id}"
    elif guest_session:
        session_key = f"guest:{guest_session}"
    else:
        # No session at all: rate-limit per client address instead of one bucket shared by every guest.
        client_host = request.client.host if request.client else "unknown"
        session_key = f"guest-ip:{client_host}"
    # Conversation memory only for identifiable conversations (never shared by IP).
    memory_key = session_key if (actor_user is not None or guest_session) else None
    return await orchestrate_agent_turn(
        db,
        req=payload,
        actor_role=actor_role,
        actor_user=actor_user,
        session_key=session_key,
        memory_key=memory_key,
    )


@router.post("/confirm")
def agent_confirm_action(
    payload: AgentConfirmRequest,
    current_user: User = Depends(require_roles(["CANDIDAT"])),
    db: Session = Depends(get_db),
):
    """Confirmation explicite d'une opération avec effet de bord (ex. préinscription, SA-63)."""
    return resolve_pending_confirmation(
        db,
        token=payload.confirmation_token,
        decision=payload.decision,
        actor_user=current_user,
    )


@router.get("/config", response_model=List[AgentToolConfigOut])
def get_agent_tools_config(
    _current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Lister les outils métier et sources autorisés pour l'agent (SA-67)."""
    return list_tool_configs(db)


@router.put("/config", response_model=List[AgentToolConfigOut])
def update_agent_tools_config(
    payload: AgentToolConfigBulkUpdate,
    current_user: User = Depends(require_roles(["RESPONSABLE", "ADMINISTRATEUR"])),
    db: Session = Depends(get_db),
):
    """Activer/désactiver ou configurer les outils et sources de l'agent (SA-67)."""
    return update_tool_configs(db, payload, actor_user_id=current_user.id)
