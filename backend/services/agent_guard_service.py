"""Garde-fous d'exécution de l'agent (SA-63) : permissions, anti-boucle, confirmation explicite."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from threading import Lock
from typing import Any, Deque, Dict, Optional, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.errors import AppError
from models.agent import AgentPendingConfirmation, AgentToolConfig
from models.application import Application
from models.catalog import Program
from models.user import User
from schemas.agent import PendingConfirmationOut
from services.agent_config_service import get_tool_config

_RATE_WINDOW_SECONDS = 300
_DUPLICATE_WINDOW_SECONDS = 60
_MAX_IDENTICAL_CALLS = 4

_rate_lock = Lock()
_session_tool_calls: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
_duplicate_calls: Dict[Tuple[str, str, str], Deque[float]] = defaultdict(deque)


def reset_rate_limits() -> None:
    """Reset in-memory rate-limit counters (useful for tests)."""
    with _rate_lock:
        _session_tool_calls.clear()
        _duplicate_calls.clear()


# Reason codes returned by the guard; the orchestrator localizes them (services/agent_messages.py).
REASON_TOOL_DISABLED = "tool_disabled"
REASON_AUTH_REQUIRED = "auth_required"
REASON_ROLE_FORBIDDEN = "role_forbidden"
REASON_RATE_LIMITED = "rate_limited"
REASON_REPETITIVE = "repetitive"


def check_tool_access(cfg: Optional[AgentToolConfig], *, actor_role: str, is_authenticated: bool) -> Optional[str]:
    """Static permission check (SA-67 config + role). Returns a reason code, or None if allowed."""
    if cfg is None or not cfg.is_enabled:
        return REASON_TOOL_DISABLED
    if cfg.requires_auth and not is_authenticated:
        return REASON_AUTH_REQUIRED
    allowed_roles = {r.strip().upper() for r in cfg.allowed_roles.split(",") if r.strip()}
    if actor_role.upper() not in allowed_roles:
        return REASON_ROLE_FORBIDDEN
    return None


def check_tool_permission_and_rate(
    db: Session,
    *,
    tool_name: str,
    actor_role: str,
    is_authenticated: bool,
    session_key: str,
    args_signature: str = "",
) -> Tuple[bool, str, Optional[str]]:
    """Verify tool config (SA-67), role permissions, and repetitive call limits (SA-63).

    Returns (allowed, trace_status, reason_code). trace_status is "executed", "blocked" or "rate_limited".
    Note: counters are in process memory (reset on restart, not shared between workers).
    """
    cfg = get_tool_config(db, tool_name)
    reason = check_tool_access(cfg, actor_role=actor_role, is_authenticated=is_authenticated)
    if reason is not None:
        return False, "blocked", reason

    now_ts = datetime.now(timezone.utc).timestamp()
    args_hash = hashlib.sha256(args_signature.encode("utf-8")).hexdigest()[:16]

    with _rate_lock:
        call_q = _session_tool_calls[(session_key, tool_name)]
        while call_q and now_ts - call_q[0] > _RATE_WINDOW_SECONDS:
            call_q.popleft()
        if len(call_q) >= cfg.max_calls_per_session:
            return False, "rate_limited", REASON_RATE_LIMITED

        dup_q = _duplicate_calls[(session_key, tool_name, args_hash)]
        while dup_q and now_ts - dup_q[0] > _DUPLICATE_WINDOW_SECONDS:
            dup_q.popleft()
        if len(dup_q) >= _MAX_IDENTICAL_CALLS:
            return False, "rate_limited", REASON_REPETITIVE

        call_q.append(now_ts)
        dup_q.append(now_ts)

    return True, "executed", None


def create_pending_confirmation(
    db: Session,
    *,
    session_key: str,
    user_id: uuid.UUID,
    tool_name: str,
    payload: Dict[str, Any],
    summary: str,
    ttl_minutes: int = 15,
) -> PendingConfirmationOut:
    """Persist a pending human confirmation request for a mutating agent action."""
    token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ttl_minutes)
    record = AgentPendingConfirmation(
        token=token,
        session_key=session_key,
        user_id=user_id,
        tool_name=tool_name,
        payload_json=json.dumps(payload, ensure_ascii=False),
        summary=summary,
        status="PENDING",
        expires_at=expires_at,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return PendingConfirmationOut(
        confirmation_token=record.token,
        tool_name=record.tool_name,
        summary=record.summary,
        expires_at=record.expires_at,
    )


def resolve_pending_confirmation(
    db: Session,
    *,
    token: str,
    decision: str,
    actor_user: User,
) -> Dict[str, Any]:
    """Execute or cancel a pending mutating action after explicit user confirmation."""
    record = db.get(AgentPendingConfirmation, token, with_for_update=True)
    if record is None:
        raise AppError("Jeton de confirmation introuvable.", status_code=404, code="confirmation_not_found")

    if record.user_id is not None and record.user_id != actor_user.id:
        raise AppError("Ce jeton de confirmation ne vous appartient pas.", status_code=403, code="forbidden")

    if record.status != "PENDING":
        raise AppError(
            f"Cette demande a déjà été traitée (statut : {record.status}).",
            status_code=409,
            code="confirmation_already_resolved",
        )

    now = datetime.now(timezone.utc)
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now > expires_at:
        record.status = "EXPIRED"
        db.commit()
        raise AppError("La demande de confirmation a expiré.", status_code=410, code="confirmation_expired")

    if decision == "cancel":
        record.status = "CANCELLED"
        db.commit()
        return {
            "status": "cancelled",
            "tool_name": record.tool_name,
            "message": "Opération annulée à la demande du candidat. Aucune donnée n'a été modifiée.",
            "application": None,
        }

    # The admin may have disabled the tool (or changed roles) since the token was issued.
    access_reason = check_tool_access(
        get_tool_config(db, record.tool_name),
        actor_role=actor_user.role,
        is_authenticated=True,
    )
    if access_reason is not None:
        record.status = "CANCELLED"
        db.commit()
        raise AppError(
            "Cette opération n'est plus autorisée par la configuration de l'agent.",
            status_code=403,
            code="agent_tool_not_allowed",
        )

    if record.tool_name != "pre_register":
        raise AppError(f"Outil non supporté pour confirmation : {record.tool_name}", status_code=400, code="unsupported_tool")

    payload = json.loads(record.payload_json)
    program_id = int(payload["program_id"])
    academic_year = str(payload["academic_year"])
    motivation_text = payload.get("motivation_text")

    program = db.get(Program, program_id)
    if program is None or not program.is_active:
        raise AppError("Formation introuvable ou inactive.", status_code=404, code="program_not_found")

    existing = db.scalar(
        select(Application).where(
            Application.candidate_id == actor_user.id,
            Application.program_id == program_id,
            Application.academic_year == academic_year,
        )
    )
    if existing is not None:
        record.status = "CONFIRMED"
        db.commit()
        return {
            "status": "already_exists",
            "tool_name": record.tool_name,
            "message": f"Vous avez déjà une candidature ({existing.application_number}) pour {program.code} ({academic_year}).",
            "application": {
                "id": existing.id,
                "application_number": existing.application_number,
                "program_id": existing.program_id,
                "program_code": program.code,
                "academic_year": existing.academic_year,
                "status": existing.status,
            },
        }

    app_number = f"APP-{academic_year[:4]}-{secrets.token_hex(3).upper()}"
    application = Application(
        application_number=app_number,
        candidate_id=actor_user.id,
        program_id=program_id,
        academic_year=academic_year,
        status="SUBMITTED",
        motivation_text=motivation_text,
        submitted_at=now,
    )
    db.add(application)
    record.status = "CONFIRMED"
    db.commit()
    db.refresh(application)

    return {
        "status": "confirmed",
        "tool_name": record.tool_name,
        "message": f"Préinscription confirmée et enregistrée sous le numéro {application.application_number} pour {program.name_fr} ({program.code}).",
        "application": {
            "id": application.id,
            "application_number": application.application_number,
            "program_id": application.program_id,
            "program_code": program.code,
            "academic_year": application.academic_year,
            "status": application.status,
        },
    }
