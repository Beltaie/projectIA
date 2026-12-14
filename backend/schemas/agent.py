"""Pydantic schemas for Agent Orchestration (SA-62, SA-63, SA-65, SA-66, SA-67)."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, Field


class AgentToolConfigOut(BaseModel):
    tool_name: str
    category: str
    source_type: Optional[str] = None
    description: str
    is_enabled: bool
    requires_auth: bool
    requires_confirmation: bool
    allowed_roles: List[str]
    max_calls_per_session: int
    updated_at: Optional[datetime] = None


class AgentToolConfigUpdateItem(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=64)
    is_enabled: Optional[bool] = None
    allowed_roles: Optional[List[str]] = None
    max_calls_per_session: Optional[int] = Field(default=None, ge=1, le=200)
    requires_confirmation: Optional[bool] = None


class AgentToolConfigBulkUpdate(BaseModel):
    tools: List[AgentToolConfigUpdateItem] = Field(..., min_length=1)


class CandidateProfileInput(BaseModel):
    diplome: Optional[str] = None
    niveau: Optional[str] = None
    moyenne: Optional[float] = Field(default=None, ge=0.0, le=20.0)
    domaine: Optional[str] = None
    objectifs: Optional[str] = None
    budget_annuel: Optional[float] = Field(default=None, ge=0.0)
    langue_formation: Optional[Literal["FR", "EN"]] = None
    institution_code: Optional[str] = None


class AgentAskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    session_id: Optional[str] = None
    institution_id: Optional[int] = None
    profile: Optional[CandidateProfileInput] = None
    use_llm: bool = False


class AgentConfirmRequest(BaseModel):
    confirmation_token: str = Field(..., min_length=8, max_length=64)
    decision: Literal["confirm", "cancel"]


class AgentToolCallTrace(BaseModel):
    tool_name: str
    source_type: Optional[str] = None
    status: Literal["executed", "blocked", "rate_limited", "needs_confirmation", "error"]
    details: Optional[str] = None


class AgentSourceCitation(BaseModel):
    source_type: str
    label: str
    details: Optional[str] = None


class PendingConfirmationOut(BaseModel):
    confirmation_token: str
    tool_name: str
    summary: str
    expires_at: datetime


class AgentAskResponse(BaseModel):
    answer: str
    intent: str
    language: str
    refused: bool = False
    needs_clarification: bool = False
    missing_profile_fields: List[str] = Field(default_factory=list)
    tool_calls: List[AgentToolCallTrace] = Field(default_factory=list)
    citations: List[AgentSourceCitation] = Field(default_factory=list)
    pending_confirmation: Optional[PendingConfirmationOut] = None
    recommendations: List[Dict[str, Any]] = Field(default_factory=list)
    available_slots: List[Dict[str, Any]] = Field(default_factory=list)
    workflow_summary: Optional[Dict[str, Any]] = None
    interview_session: Optional[Dict[str, Any]] = None
    application_created: Optional[Dict[str, Any]] = None
    profile: Optional[CandidateProfileInput] = None  # profile known so far (orientation turns only)
