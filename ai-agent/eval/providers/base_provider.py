"""Common abstract interface and error definitions for local SA-33 LLM providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class ProviderRequestError(RuntimeError):
    """Structured error raised when a local model inference call fails."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model: str,
        status: str = "error",
        http_status: Optional[int] = None,
        attempts: int = 1,
        latency_seconds: float = 0.0,
        last_attempt_latency_seconds: float = 0.0,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.model = model
        self.status = status
        self.http_status = http_status
        self.attempts = attempts
        self.latency_seconds = round(latency_seconds, 3)
        self.last_attempt_latency_seconds = round(last_attempt_latency_seconds, 3)
        self.retryable = retryable

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "status": self.status,
            "http_status": self.http_status,
            "attempts": self.attempts,
            "latency_seconds": self.latency_seconds,
            "last_attempt_latency_seconds": self.last_attempt_latency_seconds,
            "retryable": self.retryable,
            "error": self.message,
        }


class BaseLLMProvider(ABC):
    """Abstract base class exposing `provider.generate(prompt, language="fr")`."""

    provider_name: str = "base"

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    def generate(self, prompt: str, language: str = "fr") -> Dict[str, Any]:
        """Generate a response for the given prompt and language."""

    def list_available_models(self) -> List[str]:
        return []

    def unload(self) -> bool:
        return True
