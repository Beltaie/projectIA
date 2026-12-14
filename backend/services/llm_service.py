"""Local Ollama LLM communication service for SA-36 (without RAG)."""

from __future__ import annotations

from collections.abc import Sequence
import logging
import time
from typing import Any, Optional

import httpx
from starlette import status

from config.settings import ALLOWED_LLM_PROVIDERS, ALLOWED_LOCAL_LLM_HOSTS, Settings, get_settings
from core.errors import AppError

logger = logging.getLogger(__name__)

_ALLOWED_HISTORY_ROLES = {"user", "assistant"}
_CHARS_PER_TOKEN_CONSERVATIVE = 3
_MESSAGE_FRAMING_TOKENS = 8

_LANGUAGE_GUIDANCE: dict[str, str] = {
    "fr": "Réponds en français.",
    "ar_tn": "Comprends le dialecte tunisien et réponds dans une langue adaptée.",
    "arabizi": "Comprends l'Arabizi tunisien et réponds dans une langue adaptée.",
    "fr_tn": "Comprends ce mélange français/tunisien et réponds clairement.",
}


def estimate_tokens(text: str) -> int:
    """Conservative token estimator covering French, Arabic, and Arabizi text."""
    cleaned = text.strip()
    if not cleaned:
        return 0
    return max(
        1,
        (len(cleaned) + _CHARS_PER_TOKEN_CONSERVATIVE - 1) // _CHARS_PER_TOKEN_CONSERVATIVE,
        len(cleaned.split()),
    )


def _estimate_message_tokens(content: str) -> int:
    return estimate_tokens(content) + _MESSAGE_FRAMING_TOKENS


def normalize_history_messages(
    history: Optional[Sequence[Any]],
    current_question: str,
) -> tuple[list[dict[str, str]], bool]:
    """Filter roles to user/assistant, deduplicate a trailing identical question, and enforce alternation."""
    raw: list[dict[str, str]] = []
    for item in history or ():
        if isinstance(item, dict):
            role = str(item.get("role") or "").strip().lower()
            content = str(item.get("content") or "").strip()
        else:
            role = str(getattr(item, "role", "") or "").strip().lower()
            content = str(getattr(item, "content", "") or "").strip()
        if role in _ALLOWED_HISTORY_ROLES and content:
            raw.append({"role": role, "content": content})

    user_already_stored = False
    cleaned_question = current_question.strip()
    while raw and raw[-1]["role"] == "user" and raw[-1]["content"] == cleaned_question:
        user_already_stored = True
        raw.pop()

    alternating: list[dict[str, str]] = []
    for msg in raw:
        if alternating and alternating[-1]["role"] == msg["role"]:
            alternating[-1]["content"] = f"{alternating[-1]['content']}\n\n{msg['content']}"
        else:
            alternating.append(msg)

    while alternating and alternating[0]["role"] != "user":
        alternating.pop(0)

    return alternating, user_already_stored


def _ns_to_seconds(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)) and value >= 0:
        return round(float(value) / 1e9, 4)
    return None


def _build_user_message(question: str, language: Optional[str]) -> str:
    cleaned = question.strip()
    guidance = _LANGUAGE_GUIDANCE.get(language or "")
    if guidance:
        return f"{guidance}\n\nQuestion : {cleaned}"
    return cleaned


class OllamaLLMService:
    """Async client communicating strictly with local Ollama (no cloud API, no RAG)."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        cfg = settings or get_settings()
        provider = (cfg.llm_provider or "").strip().lower()
        if provider not in ALLOWED_LLM_PROVIDERS:
            raise AppError(
                "Configuration LLM invalide : seul le provider local 'ollama' est autorisé.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="llm_config_error",
            )
        self.provider = provider
        self.base_url = cfg.validate_ollama_base_url(cfg.ollama_base_url)
        host = (httpx.URL(self.base_url).host or "").lower()
        if host not in ALLOWED_LOCAL_LLM_HOSTS:
            raise AppError(
                "Configuration LLM invalide : hôte non local refusé.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="llm_config_error",
            )
        self.model = cfg.llm_model
        self.temperature = cfg.llm_temperature
        self.num_ctx = cfg.llm_num_ctx
        self.num_predict = cfg.llm_num_predict
        self.timeout_seconds = cfg.llm_timeout_seconds
        self.keep_alive = cfg.llm_keep_alive
        self.system_prompt = cfg.llm_system_prompt
        self._transport = transport

    def _create_client(self, read_timeout: float) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            timeout=read_timeout,
            connect=min(10.0, read_timeout),
        )
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            transport=self._transport,
        )

    @staticmethod
    def _extract_ollama_error_text(response: httpx.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("error"):
                return str(payload["error"])
        except Exception:
            pass
        return response.text[:300]

    @classmethod
    def _raise_for_upstream_error(cls, response: httpx.Response, model_name: str) -> None:
        err_text = cls._extract_ollama_error_text(response)
        lowered = err_text.lower()
        if response.status_code == status.HTTP_404_NOT_FOUND or any(
            marker in lowered for marker in ("model not found", "not found", "pull model manifest")
        ):
            raise AppError(
                f"Le modèle configuré '{model_name}' est absent ou indisponible dans Ollama local.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="llm_model_not_found",
                details={"model": model_name},
            )
        logger.warning("Ollama HTTP %s error: %s", response.status_code, err_text)
        raise AppError(
            "Le moteur d'inférence local Ollama a renvoyé une erreur.",
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="llm_upstream_error",
            details={"upstream_status": response.status_code},
        )

    @staticmethod
    def _matches_configured_model(entry_name: str, configured_model: str) -> bool:
        a = entry_name.strip()
        b = configured_model.strip()
        return a == b or (":" not in b and a == f"{b}:latest")

    async def check_health(self) -> dict[str, Any]:
        """Verify local Ollama availability and presence of the configured model."""
        health_timeout = min(self.timeout_seconds, 10.0)
        try:
            async with self._create_client(health_timeout) as client:
                response = await client.get("/api/tags")
        except httpx.TimeoutException as exc:
            logger.warning("Ollama health check timeout: %s", exc)
            raise AppError(
                "Le service local Ollama ne répond pas dans le délai imparti.",
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                code="llm_timeout",
            ) from exc
        except httpx.RequestError as exc:
            logger.warning("Ollama unreachable during health check: %s", exc)
            raise AppError(
                "Le service LLM local (Ollama) est inaccessible.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="llm_unavailable",
            ) from exc
        except AppError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error during Ollama health check", exc_info=exc)
            raise AppError(
                "Erreur interne lors de la vérification du service LLM.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="llm_internal_error",
            ) from exc

        if response.status_code >= 400:
            self._raise_for_upstream_error(response, self.model)

        try:
            body = response.json()
        except ValueError as exc:
            raise AppError(
                "La réponse retournée par Ollama est invalide.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_invalid_response",
            ) from exc

        if not isinstance(body, dict) or not isinstance(body.get("models"), list):
            raise AppError(
                "Format de catalogue Ollama invalide.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_invalid_response",
            )

        installed = [
            str(item.get("name") or item.get("model") or "")
            for item in body["models"]
            if isinstance(item, dict)
        ]
        model_available = any(
            self._matches_configured_model(name, self.model) for name in installed if name
        )
        if not model_available:
            raise AppError(
                f"Le modèle configuré '{self.model}' est absent dans Ollama local.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="llm_model_not_found",
                details={"model": self.model, "ollama_reachable": True},
            )

        return {
            "status": "ok",
            "provider": self.provider,
            "model": self.model,
            "ollama_reachable": True,
            "model_available": True,
        }

    def prepare_chat_messages(
        self,
        question: str,
        *,
        language: Optional[str] = None,
        history: Optional[Sequence[Any]] = None,
    ) -> tuple[list[dict[str, str]], dict[str, int]]:
        """Assemble [system, sanitized history within token budget, current user question]."""
        alternating, _ = normalize_history_messages(history, question)
        current_user_content = _build_user_message(question, language)
        if alternating and alternating[-1]["role"] == "user":
            pending_user = alternating.pop()["content"]
            current_user_content = f"{pending_user}\n\n{current_user_content}"

        system_msg = {"role": "system", "content": self.system_prompt}
        current_user_msg = {"role": "user", "content": current_user_content}

        safety_buffer = min(
            max(32, int(self.num_ctx * 0.05)),
            max(0, self.num_ctx - self.num_predict),
        )
        prompt_budget = max(0, self.num_ctx - self.num_predict - safety_buffer)
        fixed_tokens = _estimate_message_tokens(system_msg["content"]) + _estimate_message_tokens(
            current_user_msg["content"]
        )
        remaining_history_budget = max(0, prompt_budget - fixed_tokens)

        selected_rev: list[dict[str, str]] = []
        used_history_tokens = 0
        for msg in reversed(alternating):
            msg_tokens = _estimate_message_tokens(msg["content"])
            if used_history_tokens + msg_tokens > remaining_history_budget:
                break
            selected_rev.append(msg)
            used_history_tokens += msg_tokens

        selected = list(reversed(selected_rev))
        while selected and selected[0]["role"] != "user":
            removed = selected.pop(0)
            used_history_tokens -= _estimate_message_tokens(removed["content"])

        messages = [system_msg, *selected, current_user_msg]
        stats = {
            "history_messages_considered": len(alternating),
            "history_messages_used": len(selected),
            "estimated_prompt_tokens": fixed_tokens + used_history_tokens,
            "history_token_budget": remaining_history_budget,
        }
        return messages, stats

    async def generate_chat_reply(
        self,
        question: str,
        *,
        language: Optional[str] = None,
        history: Optional[Sequence[Any]] = None,
    ) -> dict[str, Any]:
        """Send a chat prompt with optional history to local Ollama /api/chat and measure latency."""
        messages, context_stats = self.prepare_chat_messages(
            question,
            language=language,
            history=history,
        )
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": self.temperature,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
            },
        }

        started = time.perf_counter()
        try:
            async with self._create_client(self.timeout_seconds) as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            logger.warning("Ollama /api/chat timeout after %.2fs", time.perf_counter() - started)
            raise AppError(
                "Le modèle local a dépassé le délai maximal de génération.",
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                code="llm_timeout",
            ) from exc
        except httpx.RequestError as exc:
            logger.warning("Ollama /api/chat connection error: %s", exc)
            raise AppError(
                "Le service LLM local (Ollama) est inaccessible ou a refusé la connexion.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="llm_unavailable",
            ) from exc
        except AppError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error calling local Ollama /api/chat", exc_info=exc)
            raise AppError(
                "Erreur interne du service LLM.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="llm_internal_error",
            ) from exc

        latency_seconds = round(time.perf_counter() - started, 3)

        if response.status_code >= 400:
            self._raise_for_upstream_error(response, self.model)

        try:
            data = response.json()
        except ValueError as exc:
            raise AppError(
                "La réponse retournée par Ollama n'est pas un JSON valide.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_invalid_response",
            ) from exc

        if not isinstance(data, dict):
            raise AppError(
                "La réponse retournée par Ollama est invalide.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_invalid_response",
            )

        if data.get("error"):
            err_msg = str(data["error"]).lower()
            if "not found" in err_msg:
                raise AppError(
                    f"Le modèle configuré '{self.model}' est absent dans Ollama local.",
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    code="llm_model_not_found",
                    details={"model": self.model},
                )
            logger.warning("Ollama embedded error in response: %s", data["error"])
            raise AppError(
                "Le moteur d'inférence local Ollama a renvoyé une erreur.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_upstream_error",
            )

        message = data.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise AppError(
                "La réponse d'Ollama ne contient pas de message texte valide.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_invalid_response",
            )

        answer_text = message["content"].strip()
        if not answer_text:
            raise AppError(
                "Le modèle local a retourné une réponse vide.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="llm_invalid_response",
            )

        finish_reason = str(
            data.get("done_reason") or ("stop" if data.get("done") else "unknown")
        )
        truncated = finish_reason.lower() == "length"

        prompt_eval_s = _ns_to_seconds(data.get("prompt_eval_duration"))
        eval_s = _ns_to_seconds(data.get("eval_duration"))
        generation_latency_s = None
        if prompt_eval_s is not None and eval_s is not None:
            generation_latency_s = round(prompt_eval_s + eval_s, 4)
        elif eval_s is not None:
            generation_latency_s = eval_s

        eval_count = data.get("eval_count")
        eval_dur_ns = data.get("eval_duration")
        tokens_per_second = None
        if (
            isinstance(eval_count, (int, float))
            and isinstance(eval_dur_ns, (int, float))
            and eval_dur_ns > 0
        ):
            tokens_per_second = round(float(eval_count) / (float(eval_dur_ns) / 1e9), 2)

        prompt_tokens = (
            int(data["prompt_eval_count"])
            if isinstance(data.get("prompt_eval_count"), (int, float))
            else None
        )
        completion_tokens = int(eval_count) if isinstance(eval_count, (int, float)) else None
        total_tokens = (
            prompt_tokens + completion_tokens
            if prompt_tokens is not None and completion_tokens is not None
            else None
        )

        return {
            "answer": answer_text,
            "model": str(data.get("model") or self.model),
            "provider": self.provider,
            "latency_seconds": latency_seconds,
            "generation_latency_seconds": generation_latency_s,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "tokens_per_second": tokens_per_second,
            "finish_reason": finish_reason,
            "truncated": truncated,
            "rag_used": False,
            "history_messages_used": context_stats["history_messages_used"],
        }


def get_llm_service() -> OllamaLLMService:
    """FastAPI dependency returning the configured local Ollama LLM service."""
    return OllamaLLMService(settings=get_settings())
