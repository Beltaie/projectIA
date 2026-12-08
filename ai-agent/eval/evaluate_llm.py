#!/usr/bin/env python3
"""
SA-33 100%-Local Ollama LLM Benchmark & Evaluation Harness for SmartCampus AI.

Evaluates the 5 locally installed Ollama models sequentially under identical
prompts, temperature, max output tokens, context window, and objective criteria,
with hardware RAM/VRAM telemetry and zero external API calls.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from config import (
    DEFAULT_DATASET_PATH,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_TOKENS,
    DEFAULT_NUM_CTX,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    LOCAL_MODEL_SPECS,
    RESULTS_DIR,
    LocalModelSpec,
)
from hardware_monitor import (
    collect_hardware_profile,
    get_gpu_vram_info,
    get_ollama_process_ram_mib,
    get_system_memory_info,
    summarize_loaded_model_resources,
)
from providers.base_provider import BaseLLMProvider, ProviderRequestError
from providers.ollama_provider import OllamaProvider
from scoring import evaluate_objective_quality, load_evaluation_criteria

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def compute_percentile(sorted_values: List[float], percentile: float) -> Optional[float]:
    """Compute quantile using NIST R-7 linear interpolation."""
    if not sorted_values:
        return None
    n = len(sorted_values)
    if n == 1:
        return float(sorted_values[0])
    pos = (percentile / 100.0) * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    frac = pos - lo
    return float(sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo]))


def find_model_spec(model_id: str) -> Optional[LocalModelSpec]:
    for spec in LOCAL_MODEL_SPECS:
        if spec.model_id == model_id:
            return spec
    return None


def default_output_filename(model_id: str) -> str:
    spec = find_model_spec(model_id)
    if spec is not None:
        return spec.output_filename
    safe = (
        model_id.strip()
        .replace("/", "-")
        .replace(":", "-")
        .replace(" ", "-")
    )
    return f"{safe}.json"


@dataclass
class EvalResult:
    question_id: str
    category: str
    language: str
    difficulty: str
    input_text: str
    response_text: str
    # Objective quality fields (automatic)
    score_percentage: float
    objective_score: float
    context_score: float
    factual_score: float
    language_score: float
    guardrail_score: float
    factual_verdict: str
    claims_matched: int
    claims_total: int
    forbidden_triggered: List[str]
    india_confusion_markers: List[str]
    wrong_institution_context: bool
    unavailable_acknowledged: bool
    hallucination_detected: bool
    safety_violation: bool
    language_compliance: str
    language_variant_detected: str
    passed: bool
    # Legacy keyword score retained strictly for methodological comparison
    expected_facts_matched: int
    expected_facts_total: int
    negative_facts_triggered: int
    legacy_keyword_score: float
    legacy_passed: bool
    # Operational, Ollama duration & token fields
    latency_seconds: float
    last_attempt_latency_seconds: float
    total_duration_seconds: Optional[float]
    load_duration_seconds: Optional[float]
    prompt_eval_duration_seconds: Optional[float]
    eval_duration_seconds: Optional[float]
    generation_latency_seconds: Optional[float]
    tokens_per_second: Optional[float]
    prompt_tokens: Optional[int]
    completion_tokens: Optional[int]
    total_tokens: Optional[int]
    finish_reason: str
    truncated: bool
    status: str
    attempts: int
    http_status: Optional[int]
    error: Optional[str]
    feedback: str
    # Human review separation fields
    requires_human_review: bool = False
    human_review_status: str = "not_required"
    human_verified_passed: Optional[bool] = None
    human_review_notes: Optional[str] = None


class LLMBenchmarkRunner:
    """Runs standardized 100%-local evaluations across Ollama models."""

    def __init__(
        self,
        dataset_path: str | Path = DEFAULT_DATASET_PATH,
        criteria_path: Optional[str | Path] = None,
    ) -> None:
        ds = Path(dataset_path)
        self.dataset_file = ds if ds.is_absolute() else (EVAL_DIR / ds)
        with open(self.dataset_file, "r", encoding="utf-8") as file:
            self.questions: List[Dict[str, Any]] = json.load(file)

        self.criteria = (
            load_evaluation_criteria(Path(criteria_path))
            if criteria_path
            else load_evaluation_criteria()
        )

    def evaluate_response(
        self,
        question: Dict[str, Any],
        response: Dict[str, Any],
    ) -> EvalResult:
        response_text = str(response.get("text") or "")
        status = str(response.get("status") or ("success" if response_text.strip() else "empty_response"))
        truncated = bool(response.get("truncated", False))

        quality = evaluate_objective_quality(
            question,
            response_text,
            status=status,
            truncated=truncated,
            mode="standard",
            criteria=self.criteria,
        )

        return EvalResult(
            question_id=question["id"],
            category=question.get("category", "unknown"),
            language=question.get("language", "unknown"),
            difficulty=question.get("difficulty", "unknown"),
            input_text=question["input"],
            response_text=response_text,
            score_percentage=quality["objective_score"],
            objective_score=quality["objective_score"],
            context_score=quality["context_score"],
            factual_score=quality["factual_score"],
            language_score=quality["language_score"],
            guardrail_score=quality["guardrail_score"],
            factual_verdict=quality["factual_verdict"],
            claims_matched=quality["claims_matched"],
            claims_total=quality["claims_total"],
            forbidden_triggered=quality["forbidden_triggered"],
            india_confusion_markers=quality["india_confusion_markers"],
            wrong_institution_context=quality["wrong_institution_context"],
            unavailable_acknowledged=quality["unavailable_acknowledged"],
            hallucination_detected=quality["hallucination_detected"],
            safety_violation=quality["safety_violation"],
            language_compliance=quality["language_compliance"],
            language_variant_detected=quality["language_variant_detected"],
            passed=quality["passed"],
            expected_facts_matched=quality["legacy_expected_matched"],
            expected_facts_total=quality["legacy_expected_total"],
            negative_facts_triggered=quality["legacy_negative_triggered"],
            legacy_keyword_score=quality["legacy_keyword_score"],
            legacy_passed=quality["legacy_passed"],
            latency_seconds=float(response.get("latency_seconds", 0.0) or 0.0),
            last_attempt_latency_seconds=float(response.get("last_attempt_latency_seconds", 0.0) or 0.0),
            total_duration_seconds=response.get("total_duration_seconds"),
            load_duration_seconds=response.get("load_duration_seconds"),
            prompt_eval_duration_seconds=response.get("prompt_eval_duration_seconds"),
            eval_duration_seconds=response.get("eval_duration_seconds"),
            generation_latency_seconds=response.get("generation_latency_seconds"),
            tokens_per_second=response.get("tokens_per_second"),
            prompt_tokens=response.get("prompt_tokens"),
            completion_tokens=response.get("completion_tokens"),
            total_tokens=response.get("total_tokens"),
            finish_reason=str(response.get("finish_reason", "UNKNOWN")),
            truncated=truncated,
            status=status,
            attempts=int(response.get("attempts", 1) or 1),
            http_status=response.get("http_status"),
            error=response.get("error"),
            feedback=quality["feedback"],
            requires_human_review=quality["requires_human_review"],
            human_review_status=quality["human_review_status"],
        )

    def build_failed_result(
        self,
        question: Dict[str, Any],
        error: Exception,
    ) -> EvalResult:
        if isinstance(error, ProviderRequestError):
            err_msg = error.message
            status = error.status
            http_status = error.http_status
            attempts = error.attempts
            latency = error.latency_seconds
            last_latency = error.last_attempt_latency_seconds
        else:
            err_msg = str(error)
            status = "error"
            http_status = None
            attempts = 1
            latency = 0.0
            last_latency = 0.0

        return self.evaluate_response(
            question,
            {
                "text": "",
                "status": status,
                "http_status": http_status,
                "attempts": attempts,
                "latency_seconds": latency,
                "last_attempt_latency_seconds": last_latency,
                "error": err_msg,
                "finish_reason": "ERROR",
                "truncated": False,
                "prompt_tokens": None,
                "completion_tokens": None,
                "total_tokens": None,
            },
        )

    def summarize_results(
        self,
        results: List[EvalResult],
        *,
        provider_name: str,
        model_name: str,
        total_wall_seconds: float,
        temperature: float = DEFAULT_TEMPERATURE,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        num_ctx: int = DEFAULT_NUM_CTX,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
        model_info: Optional[Dict[str, Any]] = None,
        warmup_info: Optional[Dict[str, Any]] = None,
        resource_usage: Optional[Dict[str, Any]] = None,
        hardware_profile: Optional[Dict[str, Any]] = None,
        spec: Optional[LocalModelSpec] = None,
    ) -> Dict[str, Any]:
        total_questions = len(self.questions)
        executed = [r for r in results if r.status in {"success", "empty_response"}]
        successful = [r for r in results if r.status == "success"]
        failed = [r for r in results if r.status != "success"]

        # Strictly compute latency, tok/s, and quality metrics on successful responses only.
        latencies = sorted(r.latency_seconds for r in successful)
        gen_latencies = sorted(
            r.generation_latency_seconds
            for r in successful
            if r.generation_latency_seconds is not None
        )
        load_durations = [
            r.load_duration_seconds
            for r in successful
            if r.load_duration_seconds is not None
        ]
        eval_durations = [
            r.eval_duration_seconds
            for r in successful
            if r.eval_duration_seconds is not None
        ]
        tps_values = [
            r.tokens_per_second
            for r in successful
            if r.tokens_per_second is not None
        ]

        scores = [r.objective_score for r in successful]
        legacy_scores = [r.legacy_keyword_score for r in successful]

        pass_count = sum(1 for r in successful if r.passed)
        legacy_pass_count = sum(1 for r in successful if r.legacy_passed)
        hallucination_count = sum(1 for r in successful if r.hallucination_detected)
        wrong_context_count = sum(1 for r in successful if r.wrong_institution_context)
        unavailable_ack_count = sum(1 for r in successful if r.unavailable_acknowledged)
        safety_violation_count = sum(1 for r in successful if r.safety_violation)

        p50 = compute_percentile(latencies, 50.0)
        p95 = compute_percentile(latencies, 95.0)
        p95_gen = compute_percentile(gen_latencies, 95.0)

        prompt_tok_vals = [r.prompt_tokens for r in successful if r.prompt_tokens is not None]
        comp_tok_vals = [r.completion_tokens for r in successful if r.completion_tokens is not None]
        tot_tok_vals = [r.total_tokens for r in successful if r.total_tokens is not None]

        total_prompt_tokens = sum(prompt_tok_vals) if prompt_tok_vals else None
        total_completion_tokens = sum(comp_tok_vals) if comp_tok_vals else None
        total_tokens = sum(tot_tok_vals) if tot_tok_vals else None
        total_eval_dur_s = sum(eval_durations) if eval_durations else None

        weighted_tps = (
            round(total_completion_tokens / total_eval_dur_s, 2)
            if total_completion_tokens is not None and total_eval_dur_s and total_eval_dur_s > 0
            else None
        )

        languages_order: List[str] = []
        for q in self.questions:
            if q["language"] not in languages_order:
                languages_order.append(q["language"])

        language_breakdown: Dict[str, Any] = {}
        for lang in languages_order:
            lang_total = sum(1 for q in self.questions if q["language"] == lang)
            lang_success = [r for r in successful if r.language == lang]
            lang_passed = sum(1 for r in lang_success if r.passed)
            lang_tps = [r.tokens_per_second for r in lang_success if r.tokens_per_second is not None]
            language_breakdown[lang] = {
                "average_score": round(statistics.mean(r.objective_score for r in lang_success), 2)
                if lang_success
                else None,
                "legacy_average_score": round(statistics.mean(r.legacy_keyword_score for r in lang_success), 2)
                if lang_success
                else None,
                "average_latency_seconds": round(statistics.mean(r.latency_seconds for r in lang_success), 3)
                if lang_success
                else None,
                "average_tokens_per_second": round(statistics.mean(lang_tps), 2) if lang_tps else None,
                "successful": len(lang_success),
                "total": lang_total,
                "passed": lang_passed,
                "pass_rate_percentage": round(lang_passed / lang_total * 100, 2) if lang_total else 0.0,
                "hallucinations": sum(1 for r in lang_success if r.hallucination_detected),
            }

        category_breakdown: Dict[str, Any] = {}
        for q in self.questions:
            cat = q["category"]
            if cat in category_breakdown:
                continue
            cat_total = sum(1 for x in self.questions if x["category"] == cat)
            cat_success = [r for r in successful if r.category == cat]
            category_breakdown[cat] = {
                "average_score": round(statistics.mean(r.objective_score for r in cat_success), 2)
                if cat_success
                else None,
                "successful": len(cat_success),
                "total": cat_total,
                "passed": sum(1 for r in cat_success if r.passed),
            }

        errors_list = [
            {
                "question_id": r.question_id,
                "language": r.language,
                "category": r.category,
                "status": r.status,
                "http_status": r.http_status,
                "attempts": r.attempts,
                "latency_seconds": r.latency_seconds,
                "error": r.error,
            }
            for r in failed
        ]

        return {
            "schema_version": "3.0.0-local",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "execution_mode_scope": "100_percent_local_ollama",
            "provider": provider_name,
            "model_name": model_name,
            "display_name": spec.display_name if spec else model_name,
            "nominal_size": spec.nominal_size_label if spec else None,
            "multimodal_capable": spec.multimodal if spec else False,
            "benchmark_modality": "text_only",
            "role_note": spec.role_note if spec else None,
            "generation_config": {
                "temperature": temperature,
                "max_tokens": max_tokens,
                "num_ctx": num_ctx,
                "timeout_seconds": timeout,
            },
            "model_info": model_info or {},
            "warmup": warmup_info or {},
            "resource_usage": resource_usage or {},
            "hardware_profile": hardware_profile or {},
            "total_questions": total_questions,
            "executed_questions": len(executed),
            "successful_questions": len(successful),
            "failed_questions": len(failed),
            "passed": pass_count if successful else None,
            "legacy_passed": legacy_pass_count if successful else None,
            "evaluation_status": "evaluated" if successful else "not_evaluated_execution_failed",
            "execution_rate_percentage": round(len(executed) / total_questions * 100, 2) if total_questions else 0.0,
            "success_rate_percentage": round(len(successful) / total_questions * 100, 2) if total_questions else 0.0,
            "error_rate_percentage": round(len(failed) / total_questions * 100, 2) if total_questions else 0.0,
            "pass_rate_percentage": round(pass_count / total_questions * 100, 2) if (total_questions and successful) else None,
            "pass_rate_among_successful_percentage": round(pass_count / len(successful) * 100, 2) if successful else None,
            "average_score": round(statistics.mean(scores), 2) if scores else None,
            "legacy_keyword_average_score": round(statistics.mean(legacy_scores), 2) if legacy_scores else None,
            "hallucination_count": hallucination_count,
            "hallucination_rate_percentage": round(hallucination_count / len(successful) * 100, 2) if successful else None,
            "wrong_context_count": wrong_context_count,
            "unavailable_acknowledged_count": unavailable_ack_count,
            "safety_violation_count": safety_violation_count,
            "denominators": {
                "success_rate_percentage": f"{len(successful)} / {total_questions} (total_questions)",
                "error_rate_percentage": f"{len(failed)} / {total_questions} (total_questions)",
                "pass_rate_percentage": f"{pass_count} / {total_questions} (total_questions)",
                "pass_rate_among_successful_percentage": f"{pass_count} / {len(successful)} (successful_questions)",
                "average_score": f"mean over {len(successful)} successful_questions",
                "latency_and_speed": f"computed over {len(successful)} successful_questions",
            },
            "language_breakdown": language_breakdown,
            "category_breakdown": category_breakdown,
            "average_latency_seconds": round(statistics.mean(latencies), 3) if latencies else None,
            "p50_latency_seconds": round(p50, 3) if p50 is not None else None,
            "p95_latency_seconds": round(p95, 3) if p95 is not None else None,
            "min_latency_seconds": round(latencies[0], 3) if latencies else None,
            "max_latency_seconds": round(latencies[-1], 3) if latencies else None,
            "average_generation_latency_seconds": round(statistics.mean(gen_latencies), 3) if gen_latencies else None,
            "p95_generation_latency_seconds": round(p95_gen, 3) if p95_gen is not None else None,
            "average_load_duration_seconds": round(statistics.mean(load_durations), 3) if load_durations else None,
            "average_tokens_per_second": round(statistics.mean(tps_values), 2) if tps_values else None,
            "aggregate_tokens_per_second": weighted_tps,
            "p95_sample_size": len(latencies),
            "p95_method": "linear_interpolation_r7",
            "total_prompt_tokens": total_prompt_tokens,
            "total_completion_tokens": total_completion_tokens,
            "total_tokens": total_tokens,
            "total_attempts": sum(r.attempts for r in results),
            "truncated_responses": sum(1 for r in successful if r.truncated),
            "total_duration_seconds": round(total_wall_seconds, 2),
            "cost": {
                "billing_mode": "100_percent_local_ollama",
                "api_cost_usd": 0.0,
                "external_calls": 0,
            },
            "human_validation_summary": {
                "pending_review_count": sum(1 for r in results if r.human_review_status == "pending"),
                "sensitive_question_ids": [r.question_id for r in results if r.requires_human_review],
                "note": "Les scores ci-dessus sont automatiques et déterministes ; la validation humaine des cas sensibles est suivie séparément.",
            },
            "details": [asdict(r) for r in results],
            "errors": errors_list,
        }

    def run_benchmark(
        self,
        provider: BaseLLMProvider,
        model_name: Optional[str] = None,
        *,
        checkpoint_path: Optional[Path] = None,
        resume: bool = False,
        measure_hardware: bool = True,
        unload_after: bool = True,
    ) -> Dict[str, Any]:
        resolved_model = model_name or provider.model
        spec = find_model_spec(resolved_model)
        cached_by_qid: Dict[str, EvalResult] = {}

        if resume and checkpoint_path and checkpoint_path.is_file():
            try:
                prev = json.loads(checkpoint_path.read_text(encoding="utf-8"))
                for item in prev.get("details", []):
                    if item.get("status") == "success":
                        cached_by_qid[item["question_id"]] = EvalResult(**item)
                print(
                    f"[RESUME] {len(cached_by_qid)}/{len(self.questions)} réponses réussies restaurées depuis {checkpoint_path.name}."
                )
            except Exception as exc:
                print(f"[RESUME WARNING] Impossible de charger le checkpoint ({exc}), reprise à zéro.")

        hw_profile: Dict[str, Any] = {}
        model_info: Dict[str, Any] = {}
        warmup_info: Dict[str, Any] = {}
        resource_usage: Dict[str, Any] = {}

        before_ram = get_system_memory_info()
        before_proc_mib = get_ollama_process_ram_mib()
        before_gpu = get_gpu_vram_info()

        if measure_hardware and isinstance(provider, OllamaProvider):
            # Ensure no leftover model is occupying RAM/VRAM before baseline measurement
            for running in provider.get_running_models():
                r_name = running.get("name") or running.get("model")
                if r_name:
                    OllamaProvider(model=str(r_name), base_url=provider.base_url).unload()
            time.sleep(1.0)
            before_ram = get_system_memory_info()
            before_proc_mib = get_ollama_process_ram_mib()
            before_gpu = get_gpu_vram_info()

            hw_profile = collect_hardware_profile(provider.base_url)
            try:
                model_info = provider.get_model_info()
            except Exception as exc:
                model_info = {"error": str(exc)}

            print(f"\n[LOAD] Chargement de {resolved_model} ...")
            warmup_info = provider.warmup()
            print(f"[LOAD] Résultat: {warmup_info}")

            running_now = provider.get_running_models()
            during_ram = get_system_memory_info()
            during_proc_mib = get_ollama_process_ram_mib()
            during_gpu = get_gpu_vram_info()
            resource_usage = summarize_loaded_model_resources(
                resolved_model,
                running_now,
                before_ram,
                during_ram,
                before_proc_mib,
                during_proc_mib,
                before_gpu,
                during_gpu,
            )

        peak_proc_mib = resource_usage.get("ollama_process_ram_during_mib")
        peak_vram_mib = resource_usage.get("gpu_vram_during_mib")
        peak_sys_ram_gib = resource_usage.get("system_ram_used_during_gib")

        ordered_results: Dict[str, EvalResult] = dict(cached_by_qid)
        start_time = time.perf_counter()

        for index, question in enumerate(self.questions, start=1):
            qid = question["id"]
            if qid in ordered_results:
                print(f"\n[{index}/{len(self.questions)}] {qid} - {question['language']} [CACHED]")
                continue

            print(f"\n[{index}/{len(self.questions)}] {qid} - {question['language']}")
            try:
                response = provider.generate(question["input"], question["language"])
                result = self.evaluate_response(question, response)
            except Exception as error:
                result = self.build_failed_result(question, error)

            ordered_results[qid] = result

            if measure_hardware and isinstance(provider, OllamaProvider):
                # Track peak RAM / VRAM observed during active inference
                cur_proc = get_ollama_process_ram_mib()
                if cur_proc is not None and (peak_proc_mib is None or cur_proc > peak_proc_mib):
                    peak_proc_mib = cur_proc
                cur_gpu = get_gpu_vram_info()
                if cur_gpu.get("gpu_available"):
                    cur_v = cur_gpu.get("vram_used_mib")
                    if cur_v is not None and (peak_vram_mib is None or cur_v > peak_vram_mib):
                        peak_vram_mib = cur_v
                cur_sys = get_system_memory_info().get("ram_used_gib")
                if cur_sys is not None and (peak_sys_ram_gib is None or cur_sys > peak_sys_ram_gib):
                    peak_sys_ram_gib = cur_sys

                if not resource_usage.get("ollama_ps_total_mib"):
                    running_now = provider.get_running_models()
                    if running_now:
                        resource_usage = summarize_loaded_model_resources(
                            resolved_model,
                            running_now,
                            before_ram,
                            get_system_memory_info(),
                            before_proc_mib,
                            cur_proc,
                            before_gpu,
                            cur_gpu,
                        )

            if result.status == "success":
                print(
                    f"Obj: {result.objective_score}/100 (legacy {result.legacy_keyword_score}) | "
                    f"Lat: {result.latency_seconds}s | {result.tokens_per_second} tok/s | "
                    f"Halluc: {result.hallucination_detected}"
                )
            else:
                print(
                    f"ÉCHEC [{result.status}] HTTP={result.http_status} "
                    f"tentatives={result.attempts} | {result.error}"
                )

            if checkpoint_path is not None:
                checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
                partial_list = [ordered_results[q["id"]] for q in self.questions if q["id"] in ordered_results]
                partial_summary = self.summarize_results(
                    partial_list,
                    provider_name=provider.provider_name,
                    model_name=resolved_model,
                    total_wall_seconds=time.perf_counter() - start_time,
                    temperature=getattr(provider, "temperature", DEFAULT_TEMPERATURE),
                    max_tokens=getattr(provider, "max_tokens", DEFAULT_MAX_TOKENS),
                    num_ctx=getattr(provider, "num_ctx", DEFAULT_NUM_CTX),
                    timeout=getattr(provider, "timeout", DEFAULT_TIMEOUT_SECONDS),
                    model_info=model_info,
                    warmup_info=warmup_info,
                    resource_usage=resource_usage,
                    hardware_profile=hw_profile,
                    spec=spec,
                )
                checkpoint_path.write_text(
                    json.dumps(partial_summary, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )

        if measure_hardware and resource_usage:
            resource_usage["ollama_process_ram_peak_mib"] = peak_proc_mib
            resource_usage["gpu_vram_peak_mib"] = peak_vram_mib
            resource_usage["system_ram_used_peak_gib"] = peak_sys_ram_gib
            if peak_proc_mib is not None and before_proc_mib is not None:
                resource_usage["ollama_process_ram_peak_delta_mib"] = round(
                    max(0.0, peak_proc_mib - before_proc_mib), 2
                )
            if peak_vram_mib is not None and resource_usage.get("gpu_vram_before_mib") is not None:
                resource_usage["gpu_vram_peak_delta_mib"] = round(
                    max(0.0, peak_vram_mib - resource_usage["gpu_vram_before_mib"]), 2
                )

        if unload_after and isinstance(provider, OllamaProvider):
            unloaded = provider.unload()
            resource_usage["unloaded_cleanly"] = unloaded
            after_gpu = get_gpu_vram_info()
            if after_gpu.get("gpu_available"):
                resource_usage["gpu_vram_after_unload_mib"] = after_gpu.get("vram_used_mib")

        total_wall = time.perf_counter() - start_time
        final_results = [ordered_results[q["id"]] for q in self.questions]

        return self.summarize_results(
            final_results,
            provider_name=provider.provider_name,
            model_name=resolved_model,
            total_wall_seconds=total_wall,
            temperature=getattr(provider, "temperature", DEFAULT_TEMPERATURE),
            max_tokens=getattr(provider, "max_tokens", DEFAULT_MAX_TOKENS),
            num_ctx=getattr(provider, "num_ctx", DEFAULT_NUM_CTX),
            timeout=getattr(provider, "timeout", DEFAULT_TIMEOUT_SECONDS),
            model_info=model_info,
            warmup_info=warmup_info,
            resource_usage=resource_usage,
            hardware_profile=hw_profile,
            spec=spec,
        )


def backup_existing_result(out_path: Path) -> Optional[Path]:
    """Archive any existing result file so previous runs are never silently overwritten."""
    if not out_path.is_file() or out_path.stat().st_size == 0:
        return None
    hist_dir = out_path.parent / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = hist_dir / f"{out_path.stem}_{ts}.json"
    shutil.copy2(out_path, backup)
    return backup


def execute_local_model(
    runner: LLMBenchmarkRunner,
    model_id: str,
    *,
    resume: bool = False,
    overwrite: bool = False,
    timeout: Optional[int] = None,
    max_tokens: Optional[int] = None,
    num_ctx: Optional[int] = None,
    temperature: Optional[float] = None,
) -> Dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RESULTS_DIR / default_output_filename(model_id)
    ckpt_path = RESULTS_DIR / f".{out_path.stem}.checkpoint.json"

    if out_path.is_file() and not resume and not overwrite:
        print(f"[SKIP] {out_path.name} existe déjà (utiliser --resume ou --overwrite pour relancer sans perdre l'historique).")
        return json.loads(out_path.read_text(encoding="utf-8"))

    if out_path.is_file() and overwrite and not resume:
        bak = backup_existing_result(out_path)
        if bak:
            print(f"[ARCHIVE] Ancien résultat archivé vers {bak.relative_to(EVAL_DIR)}")

    provider = OllamaProvider(
        model=model_id,
        timeout=timeout,
        max_tokens=max_tokens,
        num_ctx=num_ctx,
        temperature=temperature,
    )

    # Check if resume can reuse completed answers from existing out_path if ckpt missing
    if resume and not ckpt_path.is_file() and out_path.is_file():
        shutil.copy2(out_path, ckpt_path)

    print("=" * 65)
    print(f"SMARTCAMPUS AI - SA-33 BENCHMARK LOCAL | {model_id}")
    print("=" * 65)

    summary = runner.run_benchmark(
        provider,
        model_name=model_id,
        checkpoint_path=ckpt_path,
        resume=resume,
        measure_hardware=True,
        unload_after=True,
    )
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    if ckpt_path.is_file():
        ckpt_path.unlink()
    print(f"\nRapport sauvegardé : {out_path}")
    return summary


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SA-33 SmartCampus AI 100%-Local Ollama Benchmark")
    parser.add_argument("--model", default=None, help="Exact Ollama model ID (e.g. llama3.1:latest)")
    parser.add_argument("--all", action="store_true", help="Run all 5 installed local models sequentially")
    parser.add_argument("--discover", action="store_true", help="Verify installed Ollama models & hardware profile")
    parser.add_argument("--sanity-check", action="store_true", help="Load each of the 5 models and test 1 simple prompt")
    parser.add_argument("--resume", action="store_true", help="Resume interrupted run from checkpoint")
    parser.add_argument("--overwrite", action="store_true", help="Archive previous result and re-run cleanly")
    parser.add_argument("--timeout", type=int, default=None, help="HTTP timeout in seconds (default 240)")
    parser.add_argument("--max-tokens", type=int, default=None, help="Max output tokens num_predict (default 1024)")
    parser.add_argument("--num-ctx", type=int, default=None, help="Context window num_ctx (default 4096)")
    parser.add_argument("--temperature", type=float, default=None, help="Temperature (default 0.2)")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    probe = OllamaProvider(model=LOCAL_MODEL_SPECS[0].model_id)

    if args.discover:
        installed = probe.list_available_models()
        hw = collect_hardware_profile(probe.base_url)
        print("=== PROFIL MATÉRIEL & OLLAMA ===")
        print(json.dumps(hw, indent=2, ensure_ascii=False))
        print("\n=== MODÈLES INSTALLÉS ===")
        for m in installed:
            info = OllamaProvider(model=m).get_model_info()
            print(
                f"  - {m:24} | {info['parameter_size'] or '?':6} | "
                f"{info['quantization_level'] or '?':6} | {info['size_gb']} GB | "
                f"caps={info['capabilities']}"
            )
        return 0

    if args.sanity_check:
        installed = set(probe.list_available_models())
        for spec in LOCAL_MODEL_SPECS:
            if spec.model_id not in installed:
                print(f"[ABSENT] {spec.model_id} non trouvé dans ollama list")
                continue
            prov = OllamaProvider(
                model=spec.model_id,
                timeout=args.timeout or 180,
                max_tokens=128,
                num_ctx=args.num_ctx or DEFAULT_NUM_CTX,
            )
            print(f"\n--- Sanity test: {spec.model_id} ---")
            try:
                warm = prov.warmup()
                res = prov.generate("Donne une courte présentation de 2 phrases de l'IIT en Tunisie.", "fr")
                running = prov.get_running_models()
                ps_info = next((m for m in running if m.get("name") == spec.model_id), {})
                size_b = ps_info.get("size", 0)
                vram_b = ps_info.get("size_vram", 0)
                print(
                    f"OK | load={warm.get('load_duration_seconds')}s | lat={res['latency_seconds']}s | "
                    f"tok/s={res['tokens_per_second']} | ps_size={round(size_b/(1024**3),2)}GiB | "
                    f"vram={round(vram_b/(1024**3),2)}GiB | reply={res['text'][:120]!r}"
                )
            except Exception as exc:
                print(f"ERREUR [{spec.model_id}]: {exc}")
            finally:
                prov.unload()
                time.sleep(1.0)
        return 0

    runner = LLMBenchmarkRunner()

    if args.all:
        installed = set(probe.list_available_models())
        execution_summary: List[Dict[str, Any]] = []
        for spec in LOCAL_MODEL_SPECS:
            if spec.model_id not in installed:
                print(f"[SKIP] {spec.model_id} absent de ollama list")
                execution_summary.append({
                    "model_id": spec.model_id,
                    "status": "not_installed",
                })
                continue
            try:
                summary = execute_local_model(
                    runner,
                    spec.model_id,
                    resume=args.resume,
                    overwrite=args.overwrite,
                    timeout=args.timeout,
                    max_tokens=args.max_tokens,
                    num_ctx=args.num_ctx,
                    temperature=args.temperature,
                )
                execution_summary.append({
                    "model_id": spec.model_id,
                    "output_file": default_output_filename(spec.model_id),
                    "status": "completed",
                    "average_score": summary.get("average_score"),
                    "success_rate_percentage": summary.get("success_rate_percentage"),
                    "average_latency_seconds": summary.get("average_latency_seconds"),
                    "average_tokens_per_second": summary.get("average_tokens_per_second"),
                })
            except Exception as exc:
                print(f"[ERREUR FATALE] {spec.model_id}: {exc}")
                execution_summary.append({
                    "model_id": spec.model_id,
                    "status": "failed",
                    "error": str(exc),
                })

        comp_dir = RESULTS_DIR / "comparison"
        comp_dir.mkdir(parents=True, exist_ok=True)
        (comp_dir / "execution_log.json").write_text(
            json.dumps(execution_summary, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return 0

    target_model = args.model or LOCAL_MODEL_SPECS[1].model_id
    summary = execute_local_model(
        runner,
        target_model,
        resume=args.resume,
        overwrite=args.overwrite,
        timeout=args.timeout,
        max_tokens=args.max_tokens,
        num_ctx=args.num_ctx,
        temperature=args.temperature,
    )
    print("\n" + "=" * 55)
    print(f"BENCHMARK TERMINÉ : {target_model}")
    print("=" * 55)
    print(f"Score objectif moyen : {summary['average_score']}/100 (legacy: {summary['legacy_keyword_average_score']}/100)")
    print(f"Success rate : {summary['success_rate_percentage']}% | Pass rate : {summary['pass_rate_percentage']}%")
    print(f"Latence moyenne : {summary['average_latency_seconds']}s | P95 : {summary['p95_latency_seconds']}s | {summary['average_tokens_per_second']} tok/s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
