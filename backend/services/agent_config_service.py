"""Service de configuration des outils et sources de l'agent (SA-67)."""

from __future__ import annotations

from typing import Dict, List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.errors import AppError
from models.agent import AgentToolConfig
from schemas.agent import AgentToolConfigBulkUpdate, AgentToolConfigOut

DEFAULT_TOOL_DEFINITIONS: List[Dict[str, object]] = [
    {
        "tool_name": "catalog_programs",
        "category": "catalog",
        "source_type": "POSTGRES_CATALOG",
        "description": "Consulter la liste et les détails des formations publiées.",
        "is_enabled": True,
        "requires_auth": False,
        "requires_confirmation": False,
        "allowed_roles": "INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 30,
    },
    {
        "tool_name": "catalog_fees",
        "category": "catalog",
        "source_type": "POSTGRES_CATALOG",
        "description": "Consulter les tarifs officiels et promotions des formations.",
        "is_enabled": True,
        "requires_auth": False,
        "requires_confirmation": False,
        "allowed_roles": "INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 30,
    },
    {
        "tool_name": "catalog_conditions",
        "category": "catalog",
        "source_type": "POSTGRES_CATALOG",
        "description": "Consulter les conditions d'admission et prérequis des formations.",
        "is_enabled": True,
        "requires_auth": False,
        "requires_confirmation": False,
        "allowed_roles": "INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 30,
    },
    {
        "tool_name": "catalog_deadlines",
        "category": "catalog",
        "source_type": "POSTGRES_CATALOG",
        "description": "Consulter les dates limites et sessions d'admission.",
        "is_enabled": True,
        "requires_auth": False,
        "requires_confirmation": False,
        "allowed_roles": "INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 30,
    },
    {
        "tool_name": "rag_answer",
        "category": "rag",
        "source_type": "RAG_CORPUS",
        "description": "Interroger les documents officiels (règlements, brochures) via RAG.",
        "is_enabled": True,
        "requires_auth": False,
        "requires_confirmation": False,
        "allowed_roles": "INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 25,
    },
    {
        "tool_name": "orientation_recommend",
        "category": "orientation",
        "source_type": "QCM_ML",
        "description": "Analyser le profil du candidat et recommander des formations adaptées.",
        "is_enabled": True,
        "requires_auth": False,
        "requires_confirmation": False,
        "allowed_roles": "INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 20,
    },
    {
        "tool_name": "pre_register",
        "category": "application",
        "source_type": "POSTGRES_APPLICATIONS",
        "description": "Créer une préinscription candidat (opération avec modification de données).",
        "is_enabled": True,
        "requires_auth": True,
        "requires_confirmation": True,
        "allowed_roles": "CANDIDAT",
        "max_calls_per_session": 5,
    },
    {
        "tool_name": "interview_slots_list",
        "category": "interview",
        "source_type": "POSTGRES_INTERVIEWS",
        "description": "Consulter les créneaux disponibles pour un entretien d'admission.",
        "is_enabled": True,
        "requires_auth": True,
        "requires_confirmation": False,
        "allowed_roles": "CANDIDAT,RESPONSABLE,ADMINISTRATEUR",
        "max_calls_per_session": 30,
    },
    {
        "tool_name": "book_interview",
        "category": "interview",
        "source_type": "POSTGRES_INTERVIEWS",
        "description": "Réserver et confirmer un créneau d'entretien candidat (opération avec modification de données).",
        "is_enabled": True,
        "requires_auth": True,
        "requires_confirmation": True,
        "allowed_roles": "CANDIDAT",
        "max_calls_per_session": 5,
    },
    {
        "tool_name": "interactive_interview",
        "category": "interview",
        "source_type": "POSTGRES_INTERVIEWS",
        "description": "Conduire un entretien interactif d'admission (sélection/génération de questions, suivi de progression et enregistrement des réponses).",
        "is_enabled": True,
        "requires_auth": True,
        "requires_confirmation": False,
        "allowed_roles": "CANDIDAT",
        "max_calls_per_session": 50,
    },
]

VALID_ROLES = {"INVITE", "CANDIDAT", "RESPONSABLE", "ADMINISTRATEUR"}

# Tools that modify data: explicit human confirmation can never be switched off (SA-63 / SA-76).
MUTATING_TOOLS = {"pre_register", "book_interview"}


def ensure_default_tool_configs(db: Session) -> List[AgentToolConfig]:
    """Ensure all predefined agent tools exist in the database (idempotent)."""
    existing = {
        row.tool_name: row
        for row in db.scalars(select(AgentToolConfig)).all()
    }
    created = False
    for item in DEFAULT_TOOL_DEFINITIONS:
        if item["tool_name"] not in existing:
            db.add(AgentToolConfig(**item))
            created = True
    if created:
        db.commit()
    return list(db.scalars(select(AgentToolConfig).order_by(AgentToolConfig.id)).all())


def _parse_roles(raw: str) -> List[str]:
    return [r.strip().upper() for r in (raw or "").split(",") if r.strip()]


def to_tool_config_out(row: AgentToolConfig) -> AgentToolConfigOut:
    return AgentToolConfigOut(
        tool_name=row.tool_name,
        category=row.category,
        source_type=row.source_type,
        description=row.description,
        is_enabled=row.is_enabled,
        requires_auth=row.requires_auth,
        requires_confirmation=row.requires_confirmation,
        allowed_roles=_parse_roles(row.allowed_roles),
        max_calls_per_session=row.max_calls_per_session,
        updated_at=row.updated_at,
    )


def list_tool_configs(db: Session) -> List[AgentToolConfigOut]:
    rows = ensure_default_tool_configs(db)
    return [to_tool_config_out(r) for r in rows]


def get_tool_config(db: Session, tool_name: str) -> Optional[AgentToolConfig]:
    stmt = select(AgentToolConfig).where(AgentToolConfig.tool_name == tool_name)
    row = db.scalar(stmt)
    if row is None and any(d["tool_name"] == tool_name for d in DEFAULT_TOOL_DEFINITIONS):
        # Rows normally come from migration V14; seed lazily only if they are missing.
        ensure_default_tool_configs(db)
        row = db.scalar(stmt)
    return row


def update_tool_configs(
    db: Session,
    payload: AgentToolConfigBulkUpdate,
    actor_user_id: uuid.UUID,
) -> List[AgentToolConfigOut]:
    ensure_default_tool_configs(db)
    by_name = {
        row.tool_name: row
        for row in db.scalars(select(AgentToolConfig)).all()
    }
    for item in payload.tools:
        row = by_name.get(item.tool_name)
        if row is None:
            raise AppError(
                f"Outil agent inconnu : {item.tool_name}",
                status_code=404,
                code="unknown_agent_tool",
            )
        if item.is_enabled is not None:
            row.is_enabled = item.is_enabled
        if item.allowed_roles is not None:
            normalized_roles = [r.strip().upper() for r in item.allowed_roles if r.strip()]
            invalid = [r for r in normalized_roles if r not in VALID_ROLES]
            if invalid:
                raise AppError(
                    f"Rôles invalides : {', '.join(invalid)}",
                    status_code=400,
                    code="invalid_roles",
                )
            if row.requires_auth and "INVITE" in normalized_roles:
                raise AppError(
                    f"L'outil {item.tool_name} exige une authentification : le rôle INVITE ne peut pas y être ajouté.",
                    status_code=400,
                    code="invalid_roles",
                )
            row.allowed_roles = ",".join(normalized_roles)
        if item.max_calls_per_session is not None:
            row.max_calls_per_session = item.max_calls_per_session
        if item.requires_confirmation is not None:
            if item.tool_name in MUTATING_TOOLS and not item.requires_confirmation:
                raise AppError(
                    f"La confirmation explicite ne peut pas être désactivée pour {item.tool_name} (modification de données).",
                    status_code=400,
                    code="confirmation_required",
                )
            row.requires_confirmation = item.requires_confirmation
        row.updated_by = actor_user_id

    db.commit()
    return list_tool_configs(db)
