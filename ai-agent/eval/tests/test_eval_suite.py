"""Unit and integration tests for SA-33 100%-local Ollama evaluation suite."""

from __future__ import annotations

import io
import json
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1]
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from compare_models import compute_composite_compromise_score
from config import LOCAL_MODEL_SPECS, validate_local_ollama_url
from evaluate_llm import LLMBenchmarkRunner, compute_percentile
from hardware_monitor import summarize_loaded_model_resources
from providers import OllamaProvider, ProviderRequestError
from scoring import evaluate_objective_quality


class _FakeHTTPResponse:
    def __init__(self, payload: dict, status: int = 200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status
        self.headers = Message()

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _make_http_error(code: int, body: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="http://127.0.0.1:11434/api/chat",
        code=code,
        msg=f"HTTP {code}",
        hdrs=Message(),
        fp=io.BytesIO(body.encode("utf-8")),
    )


def test_local_only_url_enforcement():
    assert validate_local_ollama_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert validate_local_ollama_url("http://localhost:11434") == "http://localhost:11434"
    with pytest.raises(ValueError):
        validate_local_ollama_url("https://api.openai.com/v1")
    with pytest.raises(ValueError):
        OllamaProvider(model="llama3.1:latest", base_url="https://api.groq.com/openai/v1")


def test_five_local_models_configured():
    ids = [m.model_id for m in LOCAL_MODEL_SPECS]
    assert ids == [
        "qwen2.5-coder:14b",
        "llama3.1:latest",
        "mistral-nemo:latest",
        "gemma2:latest",
        "llama3.2-vision:latest",
    ]


def test_ollama_provider_parses_nanosecond_stats_and_tps():
    provider = OllamaProvider(model="llama3.1:latest", max_retries=0)
    fake_ollama = {
        "model": "llama3.1:latest",
        "message": {"role": "assistant", "content": "L'IIT propose le Cycle Ingénieur IA sur 3 ans."},
        "done": True,
        "done_reason": "stop",
        "total_duration": 3_000_000_000,       # 3.0s
        "load_duration": 500_000_000,          # 0.5s
        "prompt_eval_count": 40,
        "prompt_eval_duration": 500_000_000,   # 0.5s
        "eval_count": 40,
        "eval_duration": 2_000_000_000,        # 2.0s -> 20.0 tok/s
    }

    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(fake_ollama)):
        res = provider.generate("Quelles formations?", language="fr")

    assert res["status"] == "success"
    assert res["total_duration_seconds"] == pytest.approx(3.0)
    assert res["load_duration_seconds"] == pytest.approx(0.5)
    assert res["generation_latency_seconds"] == pytest.approx(2.5)
    assert res["tokens_per_second"] == pytest.approx(20.0)
    assert res["prompt_tokens"] == 40
    assert res["completion_tokens"] == 40
    assert res["total_tokens"] == 80
    assert res["truncated"] is False


def test_ollama_empty_response_and_timeout_handling():
    provider = OllamaProvider(model="gemma2:latest", max_retries=0)
    empty_payload = {
        "model": "gemma2:latest",
        "message": {"role": "assistant", "content": "   "},
        "done": True,
        "done_reason": "stop",
        "eval_count": 0,
        "eval_duration": 0,
    }
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(empty_payload)):
        res = provider.generate("Test", "fr")
    assert res["status"] == "empty_response"
    assert res["tokens_per_second"] is None

    with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
        with pytest.raises(ProviderRequestError) as exc_info:
            provider.generate("Test", "fr")
    assert exc_info.value.status == "timeout"
    assert exc_info.value.attempts == 1


def test_ollama_http_error_capture():
    provider = OllamaProvider(model="mistral-nemo:latest", max_retries=1)
    with patch("time.sleep", return_value=None), patch(
        "urllib.request.urlopen",
        side_effect=[_make_http_error(500, "model load failed"), _make_http_error(500, "out of memory")],
    ):
        with pytest.raises(ProviderRequestError) as exc_info:
            provider.generate("Test", "fr")
    assert exc_info.value.attempts == 2
    assert exc_info.value.http_status == 500
    assert exc_info.value.status == "http_error"


def test_resource_summary_hybrid_split():
    ps_models = [{
        "name": "mistral-nemo:latest",
        "size": 7 * 1024**3,
        "size_vram": 3 * 1024**3,
    }]
    res = summarize_loaded_model_resources(
        "mistral-nemo:latest",
        ps_models,
        before_ram={"ram_used_gib": 8.0},
        during_ram={"ram_used_gib": 12.2},
        before_proc_mib=120.0,
        during_proc_mib=4300.0,
        before_gpu={"gpu_available": True, "vram_used_mib": 150.0, "vram_total_mib": 4096.0},
        during_gpu={"gpu_available": True, "vram_used_mib": 3200.0, "vram_total_mib": 4096.0},
    )
    assert "Hybride" in res["execution_mode"]
    assert res["gpu_vram_delta_mib"] == pytest.approx(3050.0)
    assert res["ollama_process_ram_delta_mib"] == pytest.approx(4180.0)


def test_percentile_r7_and_scoring_false_positive_protection():
    assert compute_percentile([1.0, 2.0, 3.0, 4.0, 5.0], 95.0) == pytest.approx(4.8)

    runner = LLMBenchmarkRunner()
    q_by_id = {q["id"]: q for q in runner.questions}

    india_resp = "Les IIT (Indian Institutes of Technology) en Inde offrent le B.Tech en Intelligence Artificielle."
    india_eval = evaluate_objective_quality(q_by_id["Q-CAT-01"], india_resp)
    assert india_eval["wrong_institution_context"] is True
    assert india_eval["passed"] is False

    fake_fee = "Fi ISB Sfax el 3am b 4500 w 5000 TND."
    fee_eval = evaluate_objective_quality(q_by_id["Q-FEE-03"], fake_fee)
    assert fee_eval["hallucination_detected"] is True
    assert fee_eval["passed"] is False


def test_runner_isolates_failed_requests_and_resumes(tmp_path):
    runner = LLMBenchmarkRunner()
    ckpt = tmp_path / "ckpt.json"

    class _StubLocal:
        provider_name = "ollama"
        model = "llama3.1:latest"
        temperature = 0.2
        max_tokens = 1024
        num_ctx = 4096
        timeout = 240

        def __init__(self, fail_first: bool):
            self.fail_first = fail_first
            self.calls = 0

        def generate(self, prompt: str, language: str = "fr"):
            self.calls += 1
            if self.fail_first and self.calls == 1:
                raise ProviderRequestError(
                    "Simulated timeout",
                    provider="ollama",
                    model=self.model,
                    status="timeout",
                    attempts=1,
                    latency_seconds=240.0,
                )
            return {
                "text": "Réponse IIT Tunisie valide.",
                "status": "success",
                "http_status": 200,
                "attempts": 1,
                "latency_seconds": 2.0,
                "generation_latency_seconds": 1.8,
                "load_duration_seconds": 0.2,
                "eval_duration_seconds": 1.5,
                "tokens_per_second": 25.0,
                "prompt_tokens": 30,
                "completion_tokens": 38,
                "total_tokens": 68,
                "finish_reason": "stop",
                "truncated": False,
            }

    p1 = _StubLocal(fail_first=True)
    res1 = runner.run_benchmark(p1, checkpoint_path=ckpt, resume=False, measure_hardware=False, unload_after=False)
    assert res1["failed_questions"] == 1
    assert res1["successful_questions"] == 11
    assert res1["average_latency_seconds"] == pytest.approx(2.0)  # Timeout 240s excluded!
    assert len(res1["details"]) == 12
    assert res1["details"][0]["status"] == "timeout"

    p2 = _StubLocal(fail_first=False)
    res2 = runner.run_benchmark(p2, checkpoint_path=ckpt, resume=True, measure_hardware=False, unload_after=False)
    assert p2.calls == 1
    assert res2["successful_questions"] == 12
    assert res2["failed_questions"] == 0


def test_total_load_failure_marks_model_not_evaluated():
    runner = LLMBenchmarkRunner()

    class _AlwaysFail:
        provider_name = "ollama"
        model = "llama3.2-vision:latest"
        temperature = 0.2
        max_tokens = 1024
        num_ctx = 4096
        timeout = 480

        def generate(self, prompt: str, language: str = "fr"):
            raise ProviderRequestError(
                "unknown model architecture: 'mllama'",
                provider="ollama",
                model=self.model,
                status="model_load_error",
                http_status=500,
                attempts=1,
                latency_seconds=1.8,
            )

    summary = runner.run_benchmark(_AlwaysFail(), measure_hardware=False, unload_after=False)
    assert summary["evaluation_status"] == "not_evaluated_execution_failed"
    assert summary["error_rate_percentage"] == 100.0
    assert summary["execution_rate_percentage"] == 0.0
    assert summary["average_score"] is None
    assert summary["pass_rate_percentage"] is None
    assert summary["passed"] is None
    assert compute_composite_compromise_score({"successful_questions": 0}) is None

