"""100%-local Ollama provider implementing the SA-33 common evaluation interface."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from config import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_TOKENS,
    DEFAULT_NUM_CTX,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    build_chat_messages,
    build_user_prompt,
    get_env_float,
    get_env_int,
    get_ollama_base_url,
    validate_local_ollama_url,
)
from providers.base_provider import BaseLLMProvider, ProviderRequestError

RETRYABLE_HTTP_CODES = {500, 502, 503, 504}


class OllamaProvider(BaseLLMProvider):
    """Local Ollama provider using /api/chat (no external API calls or fallbacks)."""

    provider_name = "ollama"

    def __init__(
        self,
        model: str,
        *,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
        max_retries: Optional[int] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        num_ctx: Optional[int] = None,
        keep_alive: str | int = "10m",
    ) -> None:
        super().__init__(model=model)
        self.base_url = (
            validate_local_ollama_url(base_url)
            if base_url is not None
            else get_ollama_base_url()
        )
        self.timeout = timeout if timeout is not None else get_env_int("LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
        self.max_retries = max_retries if max_retries is not None else get_env_int("LLM_MAX_RETRIES", DEFAULT_MAX_RETRIES)
        self.temperature = temperature if temperature is not None else get_env_float("LLM_TEMPERATURE", DEFAULT_TEMPERATURE)
        self.max_tokens = max_tokens if max_tokens is not None else get_env_int("LLM_MAX_TOKENS", DEFAULT_MAX_TOKENS)
        self.num_ctx = num_ctx if num_ctx is not None else get_env_int("OLLAMA_NUM_CTX", DEFAULT_NUM_CTX)
        self.keep_alive = keep_alive

    def _request_json(
        self,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        method: str = "POST",
        timeout: Optional[int] = None,
    ) -> tuple[Dict[str, Any], int]:
        url = f"{self.base_url}{path}"
        data_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
            status_code = getattr(resp, "status", 200)
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
            return body, status_code

    def list_available_models(self) -> List[str]:
        data, _ = self._request_json("/api/tags", payload=None, method="GET", timeout=15)
        return sorted(str(m.get("name")) for m in data.get("models", []) if m.get("name"))

    def get_tags_catalog(self) -> Dict[str, Dict[str, Any]]:
        data, _ = self._request_json("/api/tags", payload=None, method="GET", timeout=15)
        return {
            str(m.get("name")): m
            for m in data.get("models", [])
            if m.get("name")
        }

    def get_model_info(self) -> Dict[str, Any]:
        tags = self.get_tags_catalog()
        tag_entry = tags.get(self.model, {})
        show_data, _ = self._request_json(
            "/api/show",
            payload={"model": self.model},
            method="POST",
            timeout=15,
        )
        size_bytes = int(tag_entry.get("size", 0) or 0)
        details = tag_entry.get("details") or show_data.get("details") or {}
        model_info = show_data.get("model_info") or {}
        ctx_len = None
        for k, v in model_info.items():
            if k.endswith(".context_length"):
                ctx_len = v
                break
        return {
            "model_id": self.model,
            "size_bytes": size_bytes,
            "size_gb": round(size_bytes / (1000**3), 2) if size_bytes else None,
            "size_gib": round(size_bytes / (1024**3), 2) if size_bytes else None,
            "parameter_size": details.get("parameter_size"),
            "quantization_level": details.get("quantization_level"),
            "family": details.get("family"),
            "capabilities": show_data.get("capabilities") or [],
            "context_length_native": ctx_len,
            "configured_num_ctx": self.num_ctx,
            "digest": tag_entry.get("digest"),
        }

    def get_running_models(self) -> List[Dict[str, Any]]:
        data, _ = self._request_json("/api/ps", payload=None, method="GET", timeout=10)
        return list(data.get("models", []))

    def warmup(self) -> Dict[str, Any]:
        """Preload the model into memory and capture pure cold-load timing."""
        t0 = time.perf_counter()
        try:
            data, _ = self._request_json(
                "/api/chat",
                payload={
                    "model": self.model,
                    "messages": [],
                    "keep_alive": self.keep_alive,
                    "options": {"num_ctx": self.num_ctx},
                },
                method="POST",
                timeout=max(self.timeout, 180),
            )
            wall = round(time.perf_counter() - t0, 3)
            load_ns = data.get("load_duration")
            return {
                "loaded": True,
                "wall_seconds": wall,
                "load_duration_seconds": round(load_ns / 1e9, 3) if load_ns is not None else wall,
                "done_reason": data.get("done_reason"),
            }
        except Exception as exc:
            return {
                "loaded": False,
                "wall_seconds": round(time.perf_counter() - t0, 3),
                "error": str(exc),
            }

    def unload(self) -> bool:
        """Unload this model from RAM/VRAM (`keep_alive=0`) and wait until /api/ps confirms eviction."""
        try:
            self._request_json(
                "/api/chat",
                payload={"model": self.model, "messages": [], "keep_alive": 0},
                method="POST",
                timeout=30,
            )
        except Exception:
            try:
                self._request_json(
                    "/api/generate",
                    payload={"model": self.model, "prompt": "", "keep_alive": 0},
                    method="POST",
                    timeout=30,
                )
            except Exception:
                return False

        deadline = time.perf_counter() + 20.0
        while time.perf_counter() < deadline:
            try:
                running = self.get_running_models()
                if not any(m.get("name") == self.model or m.get("model") == self.model for m in running):
                    return True
            except Exception:
                return False
            time.sleep(0.5)
        return False

    def generate(
        self,
        prompt: str,
        language: str = "fr",
        *,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Generate a local Ollama /api/chat completion for single or multi-turn prompts."""
        if messages is not None:
            chat_messages = [dict(msg) for msg in messages]
            if system_prompt is not None and (
                not chat_messages or chat_messages[0].get("role") != "system"
            ):
                chat_messages.insert(0, {"role": "system", "content": system_prompt})
        elif system_prompt is not None:
            chat_messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": build_user_prompt(prompt, language)},
            ]
        else:
            chat_messages = build_chat_messages(prompt, language)

        payload = {
            "model": self.model,
            "messages": chat_messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": self.temperature,
                "num_predict": self.max_tokens,
                "num_ctx": self.num_ctx,
            },
        }

        total_start = time.perf_counter()
        last_attempt_latency = 0.0

        for attempt in range(self.max_retries + 1):
            attempt_start = time.perf_counter()
            try:
                data, status_code = self._request_json(
                    "/api/chat",
                    payload=payload,
                    method="POST",
                    timeout=self.timeout,
                )
                last_attempt_latency = time.perf_counter() - attempt_start
                total_wall = time.perf_counter() - total_start

                if "error" in data and data["error"]:
                    raise ProviderRequestError(
                        f"Ollama model error: {data['error']}",
                        provider=self.provider_name,
                        model=self.model,
                        status="model_load_or_runtime_error",
                        http_status=status_code,
                        attempts=attempt + 1,
                        latency_seconds=total_wall,
                        last_attempt_latency_seconds=last_attempt_latency,
                        retryable=False,
                    )

                message = data.get("message") or {}
                text = str(message.get("content") or "")
                finish_reason = str(data.get("done_reason") or ("stop" if data.get("done") else "unknown"))
                truncated = finish_reason.lower() == "length"

                # Ollama reports durations in nanoseconds. Convert cleanly or leave None if absent.
                total_dur_ns = data.get("total_duration")
                load_dur_ns = data.get("load_duration")
                prompt_eval_dur_ns = data.get("prompt_eval_duration")
                eval_dur_ns = data.get("eval_duration")
                prompt_eval_count = data.get("prompt_eval_count")
                eval_count = data.get("eval_count")

                total_duration_s = round(total_dur_ns / 1e9, 4) if isinstance(total_dur_ns, (int, float)) else None
                load_duration_s = round(load_dur_ns / 1e9, 4) if isinstance(load_dur_ns, (int, float)) else None
                prompt_eval_duration_s = (
                    round(prompt_eval_dur_ns / 1e9, 4) if isinstance(prompt_eval_dur_ns, (int, float)) else None
                )
                eval_duration_s = round(eval_dur_ns / 1e9, 4) if isinstance(eval_dur_ns, (int, float)) else None

                generation_latency_s = None
                if prompt_eval_duration_s is not None and eval_duration_s is not None:
                    generation_latency_s = round(prompt_eval_duration_s + eval_duration_s, 4)
                elif eval_duration_s is not None:
                    generation_latency_s = eval_duration_s

                tokens_per_second = None
                if (
                    isinstance(eval_count, (int, float))
                    and isinstance(eval_dur_ns, (int, float))
                    and eval_dur_ns > 0
                ):
                    tokens_per_second = round(float(eval_count) / (float(eval_dur_ns) / 1e9), 2)

                prompt_tokens = int(prompt_eval_count) if prompt_eval_count is not None else None
                completion_tokens = int(eval_count) if eval_count is not None else None
                total_tokens = (
                    (prompt_tokens + completion_tokens)
                    if prompt_tokens is not None and completion_tokens is not None
                    else None
                )

                return {
                    "text": text,
                    "provider": self.provider_name,
                    "model": str(data.get("model") or self.model),
                    "latency_seconds": round(total_wall, 3),
                    "last_attempt_latency_seconds": round(last_attempt_latency, 3),
                    "total_duration_seconds": total_duration_s,
                    "load_duration_seconds": load_duration_s,
                    "prompt_eval_duration_seconds": prompt_eval_duration_s,
                    "eval_duration_seconds": eval_duration_s,
                    "generation_latency_seconds": generation_latency_s,
                    "tokens_per_second": tokens_per_second,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                    "thoughts_tokens": 0,
                    "finish_reason": finish_reason,
                    "truncated": truncated,
                    "attempts": attempt + 1,
                    "http_status": status_code,
                    "status": "success" if text.strip() else "empty_response",
                    "raw_ollama_stats": {
                        "total_duration_ns": total_dur_ns,
                        "load_duration_ns": load_dur_ns,
                        "prompt_eval_count": prompt_eval_count,
                        "prompt_eval_duration_ns": prompt_eval_dur_ns,
                        "eval_count": eval_count,
                        "eval_duration_ns": eval_dur_ns,
                    },
                }

            except ProviderRequestError:
                raise

            except urllib.error.HTTPError as error:
                last_attempt_latency = time.perf_counter() - attempt_start
                total_wall = time.perf_counter() - total_start
                err_body = error.read().decode("utf-8", errors="replace")
                non_retryable_loader = any(
                    marker in err_body.lower()
                    for marker in ("unknown model architecture", "model not found", "pull model manifest")
                )
                retryable = (error.code in RETRYABLE_HTTP_CODES) and not non_retryable_loader
                if retryable and attempt < self.max_retries:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise ProviderRequestError(
                    f"Ollama HTTP {error.code}: {err_body[:500]}",
                    provider=self.provider_name,
                    model=self.model,
                    status="model_load_error" if non_retryable_loader else "http_error",
                    http_status=error.code,
                    attempts=attempt + 1,
                    latency_seconds=total_wall,
                    last_attempt_latency_seconds=last_attempt_latency,
                    retryable=retryable,
                ) from error

            except (TimeoutError, urllib.error.URLError, OSError) as error:
                last_attempt_latency = time.perf_counter() - attempt_start
                total_wall = time.perf_counter() - total_start
                is_timeout = isinstance(error, TimeoutError) or "timed out" in str(error).lower()
                if attempt < self.max_retries and not is_timeout:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise ProviderRequestError(
                    f"Ollama {'timeout' if is_timeout else 'connection error'}: {error}",
                    provider=self.provider_name,
                    model=self.model,
                    status="timeout" if is_timeout else "connection_error",
                    http_status=None,
                    attempts=attempt + 1,
                    latency_seconds=total_wall,
                    last_attempt_latency_seconds=last_attempt_latency,
                    retryable=True,
                ) from error

        total_wall = time.perf_counter() - total_start
        raise ProviderRequestError(
            "Ollama : nombre maximal de tentatives atteint.",
            provider=self.provider_name,
            model=self.model,
            status="max_retries_exceeded",
            http_status=None,
            attempts=self.max_retries + 1,
            latency_seconds=total_wall,
            last_attempt_latency_seconds=last_attempt_latency,
            retryable=True,
        )
