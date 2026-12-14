"""Unit tests for SA-36 local Ollama LLM configuration, schemas, and service."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from config.settings import Settings
from core.errors import AppError
from schemas.llm import LLMChatRequest
from services.llm_service import OllamaLLMService


def _make_settings(**overrides) -> Settings:
    defaults = {
        "llm_provider": "ollama",
        "ollama_base_url": "http://127.0.0.1:11434",
        "llm_model": "gemma2:latest",
        "llm_temperature": 0.2,
        "llm_num_ctx": 4096,
        "llm_num_predict": 1024,
        "llm_timeout_seconds": 30.0,
        "llm_keep_alive": "10m",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_settings_defaults_and_docker_url_allowed() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "ollama"
    assert cfg.ollama_base_url == "http://127.0.0.1:11434"
    assert cfg.llm_model == "gemma2:latest"
    assert cfg.llm_temperature == 0.2
    assert cfg.llm_num_ctx == 4096
    assert cfg.llm_num_predict == 1024
    assert cfg.llm_timeout_seconds == 480.0
    assert cfg.llm_keep_alive == "10m"

    for allowed_url in (
        "http://127.0.0.1:11434",
        "http://localhost:11434/",
        "http://[::1]:11434",
        "http://host.docker.internal:11434",
    ):
        docker_cfg = Settings(_env_file=None, ollama_base_url=allowed_url)
        assert docker_cfg.ollama_base_url == allowed_url.rstrip("/")


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://api.openai.com/v1",
        "https://generativelanguage.googleapis.com",
        "http://192.168.1.50:11434",
        "ftp://localhost:11434",
        "http://user:secret@localhost:11434",
    ],
)
def test_settings_rejects_non_local_or_cloud_urls(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ollama_base_url=bad_url)


@pytest.mark.parametrize("bad_provider", ["openai", "gemini", "anthropic", "vllm", ""])
def test_settings_rejects_non_ollama_provider(bad_provider: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_provider=bad_provider)


def test_llm_chat_request_validation() -> None:
    sid = uuid4()
    req = LLMChatRequest(question="  Quelles sont les filières de l'IIT ?  ", language="fr", session_id=sid)
    assert req.question == "Quelles sont les filières de l'IIT ?"
    assert req.language == "fr"
    assert req.session_id == sid

    with pytest.raises(ValidationError):
        LLMChatRequest(question="   ")

    with pytest.raises(ValidationError):
        LLMChatRequest(question="Bonjour", extra_field="unexpected")

    with pytest.raises(ValidationError):
        LLMChatRequest(question="Bonjour", language="en")

    too_long = "a" * (Settings(_env_file=None).max_message_length + 1)
    with pytest.raises(ValidationError):
        LLMChatRequest(question=too_long)


def test_generate_chat_reply_success_and_telemetry() -> None:
    captured_payload: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/chat"
        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "gemma2:latest",
                "message": {"role": "assistant", "content": "  Marhba! L'IIT propose l'ingénierie informatique.  "},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 42,
                "eval_count": 20,
                "prompt_eval_duration": 500_000_000,
                "eval_duration": 1_000_000_000,
            },
        )

    service = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(handler))
    result = asyncio.run(service.generate_chat_reply("Chnowa les filières fi IIT ?", language="arabizi"))

    assert captured_payload["model"] == "gemma2:latest"
    assert captured_payload["stream"] is False
    assert captured_payload["keep_alive"] == "10m"
    assert captured_payload["options"] == {"temperature": 0.2, "num_ctx": 4096, "num_predict": 1024}
    assert captured_payload["messages"][0]["role"] == "system"
    assert "Arabizi" in captured_payload["messages"][1]["content"]
    assert "Chnowa les filières fi IIT ?" in captured_payload["messages"][1]["content"]

    assert result["answer"] == "Marhba! L'IIT propose l'ingénierie informatique."
    assert result["model"] == "gemma2:latest"
    assert result["provider"] == "ollama"
    assert result["rag_used"] is False
    assert result["truncated"] is False
    assert result["finish_reason"] == "stop"
    assert result["prompt_tokens"] == 42
    assert result["completion_tokens"] == 20
    assert result["total_tokens"] == 62
    assert result["tokens_per_second"] == 20.0
    assert result["generation_latency_seconds"] == 1.5
    assert result["latency_seconds"] >= 0.0


def test_generate_chat_reply_marks_truncated_when_length_reached() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "gemma2:latest",
                "message": {"role": "assistant", "content": "Réponse partielle"},
                "done": True,
                "done_reason": "length",
            },
        )

    service = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(handler))
    result = asyncio.run(service.generate_chat_reply("Explique tout"))
    assert result["truncated"] is True
    assert result["finish_reason"] == "length"


@pytest.mark.parametrize(
    ("exc_cls", "expected_status", "expected_code"),
    [
        (httpx.ConnectError, 503, "llm_unavailable"),
        (httpx.ReadTimeout, 504, "llm_timeout"),
    ],
)
def test_generate_chat_reply_network_errors(exc_cls, expected_status: int, expected_code: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc_cls("network error", request=request)

    service = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(AppError) as err:
        asyncio.run(service.generate_chat_reply("Bonjour"))

    assert err.value.status_code == expected_status
    assert err.value.code == expected_code


@pytest.mark.parametrize(
    ("status_code", "body", "expected_status", "expected_code"),
    [
        (404, {"error": "model 'gemma2:latest' not found"}, 503, "llm_model_not_found"),
        (500, {"error": "cuda out of memory"}, 502, "llm_upstream_error"),
        (200, {"error": "model 'gemma2:latest' not found"}, 503, "llm_model_not_found"),
        (200, {"error": "runner exited unexpectedly"}, 502, "llm_upstream_error"),
        (200, {"message": {"role": "assistant", "content": "   "}}, 502, "llm_invalid_response"),
        (200, {"done": True}, 502, "llm_invalid_response"),
    ],
)
def test_generate_chat_reply_upstream_and_invalid_payloads(
    status_code: int,
    body: dict,
    expected_status: int,
    expected_code: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body)

    service = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(AppError) as err:
        asyncio.run(service.generate_chat_reply("Bonjour"))

    assert err.value.status_code == expected_status
    assert err.value.code == expected_code


def test_generate_chat_reply_malformed_json_and_unexpected_exception() -> None:
    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{not-json", headers={"content-type": "application/json"})

    service = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(bad_json_handler))
    with pytest.raises(AppError) as err:
        asyncio.run(service.generate_chat_reply("Bonjour"))
    assert err.value.status_code == 502
    assert err.value.code == "llm_invalid_response"

    def crash_handler(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("boom secret detail")

    service_crash = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(crash_handler))
    with pytest.raises(AppError) as err_crash:
        asyncio.run(service_crash.generate_chat_reply("Bonjour"))
    assert err_crash.value.status_code == 500
    assert err_crash.value.code == "llm_internal_error"
    assert "boom secret detail" not in err_crash.value.message


def test_check_health_success_and_error_cases() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "gemma2:latest"}, {"name": "llama3.1:latest"}]})

    service_ok = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(ok_handler))
    health = asyncio.run(service_ok.check_health())
    assert health == {
        "status": "ok",
        "provider": "ollama",
        "model": "gemma2:latest",
        "ollama_reachable": True,
        "model_available": True,
    }

    # Implicit :latest tag match when llm_model omits tag
    service_notag = OllamaLLMService(
        settings=_make_settings(llm_model="gemma2"),
        transport=httpx.MockTransport(ok_handler),
    )
    assert asyncio.run(service_notag.check_health())["model_available"] is True

    # Model missing from /api/tags
    def missing_model_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "mistral-nemo:latest"}]})

    service_missing = OllamaLLMService(
        settings=_make_settings(),
        transport=httpx.MockTransport(missing_model_handler),
    )
    with pytest.raises(AppError) as err_missing:
        asyncio.run(service_missing.check_health())
    assert err_missing.value.status_code == 503
    assert err_missing.value.code == "llm_model_not_found"

    # Unreachable Ollama
    def down_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    service_down = OllamaLLMService(settings=_make_settings(), transport=httpx.MockTransport(down_handler))
    with pytest.raises(AppError) as err_down:
        asyncio.run(service_down.check_health())
    assert err_down.value.status_code == 503
    assert err_down.value.code == "llm_unavailable"
