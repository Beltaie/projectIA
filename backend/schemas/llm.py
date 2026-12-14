from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from config.settings import settings


class LLMChatRequest(BaseModel):
    """Validated user request for local Ollama chat generation (without RAG)."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(
        min_length=1,
        max_length=settings.max_message_length,
        description="Question envoyée par l'utilisateur au modèle local.",
    )
    language: Optional[Literal["fr", "ar_tn", "arabizi", "fr_tn"]] = Field(
        default=None,
        description="Indication linguistique optionnelle (fr, ar_tn, arabizi, fr_tn).",
    )
    session_id: Optional[UUID] = Field(
        default=None,
        description="Identifiant de session visiteur utilisé uniquement pour la vérification d'accès X-Session-Token.",
    )


class LLMChatResponse(BaseModel):
    """Structured JSON response returned by the local LLM endpoint."""

    model_config = ConfigDict(protected_namespaces=())

    answer: str
    model: str
    provider: str = "ollama"
    latency_seconds: float
    generation_latency_seconds: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    tokens_per_second: Optional[float] = None
    finish_reason: str = "stop"
    truncated: bool = False
    rag_used: bool = False
    history_messages_used: int = 0
    session_id: Optional[UUID] = None


class LLMHealthResponse(BaseModel):
    """Availability status of the local Ollama server and configured Gemma 2 model."""

    model_config = ConfigDict(protected_namespaces=())

    status: str
    provider: str
    model: str
    ollama_reachable: bool
    model_available: bool
