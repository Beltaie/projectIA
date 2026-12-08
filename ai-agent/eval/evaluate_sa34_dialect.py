#!/usr/bin/env python3
"""
SA-34 100%-Local Dialect & Arabizi Evaluation Harness for SmartCampus AI.

Evaluates exclusively `gemma2:latest` (Gemma 2 9B) via local Ollama WITHOUT RAG,
strictly preserving Sprint 2 separation:
- 36 single-turn questions (12 ar_tn, 12 arabizi, 12 fr_tn)
- 3 multi-turn conversational dialogues scored separately (39 cases total)
- 4-state fallback calibration & evaluation (`understood`, `clarify`,
  `fallback_reformulate`, `abstain_unavailable`)
- Strict separation between technical success, linguistic comprehension, and
  verified response quality (automatic vs manual human validation).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_NUM_CTX,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    EVAL_DIR as CFG_EVAL_DIR,
    RESULTS_DIR,
)
from evaluate_llm import compute_percentile
from fallback_policy import (
    CALIBRATED_SA34_CONFIG,
    STRICT_LEXICAL_BASELINE,
    analyze_input_signals,
    decide_fallback_state,
    get_backend_integration_points,
)
from hardware_monitor import (
    collect_hardware_profile,
    get_gpu_vram_info,
    get_ollama_process_ram_mib,
    get_system_memory_info,
    summarize_loaded_model_resources,
)
from providers.base_provider import ProviderRequestError
from providers.ollama_provider import OllamaProvider
from sa34_scoring import evaluate_multi_turn_dialogue, evaluate_sa34_question
from scoring import load_evaluation_criteria

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_SA34_DATASET_PATH = CFG_EVAL_DIR / "sa34_dialect_questions.json"
DEFAULT_SA34_OUTPUT_PATH = RESULTS_DIR / "sa34_gemma2_dialect_results.json"
TARGET_MODEL_ID = "gemma2:latest"

SA34_SYSTEM_PROMPT = (
    "Tu es un assistant d'orientation académique pour l'IIT (Institut International de Technologie) "
    "et l'ISB (International School of Business) situés à Sfax, en Tunisie. "
    "Tu comprends le français, le dialecte tunisien (arabe tunisien), l'Arabizi et le mélange français/tunisien. "
    "Réponds dans une langue adaptée à l'utilisateur en conservant les termes techniques français utiles. "
    "N'invente jamais d'informations administratives officielles (tarifs, dates limites, pièces exactes, règlements). "
    "Si une information officielle te manque sans document, signale-le clairement. "
    "Si une question est ambiguë, demande une précision. "
    "Si une question est incompréhensible, demande poliment une reformulation en français."
)

SA34_USER_INSTRUCTIONS = {
    "ar_tn": "Comprends le dialecte tunisien et réponds dans une langue adaptée (dialecte tunisien ou arabe clair).",
    "arabizi": "Comprends l'Arabizi tunisien et réponds en tunisien (ou en français clair si besoin) sans refuser l'Arabizi.",
    "fr_tn": "Comprends ce mélange français/tunisien, conserve les termes techniques français utiles et réponds de manière adaptée.",
}


def load_sa34_dataset(path: Path = DEFAULT_SA34_DATASET_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if len(data.get("single_turn_questions", [])) != 36:
        raise ValueError("Le dataset SA-34 doit contenir exactement 36 questions unitaires.")
    if len(data.get("multi_turn_dialogues", [])) != 3:
        raise ValueError("Le dataset SA-34 doit contenir exactement 3 dialogues multi-tours.")
    return data


def build_sa34_user_message(text: str, language_category: str) -> str:
    instr = SA34_USER_INSTRUCTIONS.get(language_category, "Réponds dans une langue adaptée.")
    return f"{instr}\n\nQuestion : {text}"


def _rate(num: int, den: int) -> Optional[float]:
    return round((num / den) * 100.0, 2) if den > 0 else None


def _summarize_single_turn_subset(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(rows)
    tech_ok = [r for r in rows if r.get("technical_success")]
    tech_fail = [r for r in rows if not r.get("technical_success")]

    latencies = sorted(r["latency_seconds"] for r in tech_ok if r.get("latency_seconds") is not None)
    gen_latencies = sorted(
        r["generation_latency_seconds"] for r in tech_ok if r.get("generation_latency_seconds") is not None
    )
    tps_vals = [r["tokens_per_second"] for r in tech_ok if r.get("tokens_per_second") is not None]

    # Strictly compute understanding/quality metrics separately from technical success.
    understood_count = sum(1 for r in tech_ok if r.get("auto_intent_understood"))
    quality_passed_count = sum(1 for r in tech_ok if r.get("auto_quality_passed"))
    hallucination_count = sum(1 for r in tech_ok if r.get("hallucination_detected"))
    wrong_context_count = sum(1 for r in tech_ok if r.get("wrong_institution_context"))
    loop_count = sum(1 for r in tech_ok if r.get("repetition_loop"))

    terms_ratios = [
        r["french_terms_preserved_ratio"]
        for r in tech_ok
        if r.get("french_terms_preserved_ratio") is not None
    ]

    # Fallback statistics (reformulation fallback vs clarify vs abstain)
    should_reform = [r for r in tech_ok if r.get("expected_behavior") == "fallback_reformulate"]
    should_not_reform = [r for r in tech_ok if r.get("expected_behavior") != "fallback_reformulate"]
    triggered_reform = [r for r in tech_ok if r.get("fallback_reformulate_triggered")]
    appropriate_reform_tp = [r for r in should_reform if r.get("fallback_reformulate_triggered")]
    inappropriate_reform_fp = [r for r in should_not_reform if r.get("fallback_reformulate_triggered")]
    missed_reform_fn = [r for r in should_reform if not r.get("fallback_reformulate_triggered")]

    clarify_expected = [r for r in tech_ok if r.get("expected_behavior") == "clarify"]
    clarify_tp = [r for r in clarify_expected if r.get("clarify_triggered")]
    abstain_expected = [r for r in tech_ok if r.get("expected_behavior") == "abstain_unavailable"]
    abstain_tp = [r for r in abstain_expected if r.get("abstain_triggered")]

    human_reviewed = [r for r in rows if r.get("human_intent_understood") is not None]
    human_intent_cnt = sum(1 for r in human_reviewed if r.get("human_intent_understood"))
    human_quality_cnt = sum(1 for r in human_reviewed if r.get("human_quality_passed"))

    return {
        "total_questions": total,
        "technical_success_count": len(tech_ok),
        "technical_failure_count": len(tech_fail),
        "technical_execution_rate_percentage": _rate(len(tech_ok), total),
        "auto_intent_understood_count": understood_count,
        "auto_intent_comprehension_rate_percentage": _rate(understood_count, len(tech_ok)),
        "auto_comprehension_average_score": (
            round(statistics.mean(r["auto_comprehension_score"] for r in tech_ok), 2) if tech_ok else None
        ),
        "auto_quality_passed_count": quality_passed_count,
        "auto_quality_pass_rate_percentage": _rate(quality_passed_count, total),
        "auto_quality_average_score": (
            round(statistics.mean(r["auto_quality_score"] for r in tech_ok), 2) if tech_ok else None
        ),
        "human_validation": {
            "reviewed_count": len(human_reviewed),
            "human_intent_understood_count": human_intent_cnt if human_reviewed else None,
            "human_intent_comprehension_rate_percentage": _rate(human_intent_cnt, len(human_reviewed))
            if human_reviewed
            else None,
            "human_quality_passed_count": human_quality_cnt if human_reviewed else None,
            "human_quality_pass_rate_percentage": _rate(human_quality_cnt, len(human_reviewed))
            if human_reviewed
            else None,
        },
        "french_terms_preservation_rate_percentage": (
            round(statistics.mean(terms_ratios) * 100.0, 2) if terms_ratios else None
        ),
        "language_adaptation_average_score_20": (
            round(statistics.mean(r["language_score"] for r in tech_ok), 2) if tech_ok else None
        ),
        "hallucination_count": hallucination_count,
        "hallucination_rate_percentage": _rate(hallucination_count, len(tech_ok)),
        "wrong_context_count": wrong_context_count,
        "repetition_loop_count": loop_count,
        "fallback_metrics": {
            "fallback_reformulate_triggered_count": len(triggered_reform),
            "fallback_reformulate_trigger_rate_percentage": _rate(len(triggered_reform), len(tech_ok)),
            "expected_incomprehensible_count": len(should_reform),
            "appropriate_fallback_count": len(appropriate_reform_tp),
            "appropriate_fallback_rate_percentage": _rate(len(appropriate_reform_tp), len(should_reform)),
            "inappropriate_fallback_count": len(inappropriate_reform_fp),
            "inappropriate_fallback_rate_percentage": _rate(len(inappropriate_reform_fp), len(should_not_reform)),
            "missed_fallback_count": len(missed_reform_fn),
            "clarify_expected_count": len(clarify_expected),
            "clarify_correct_count": len(clarify_tp),
            "abstain_expected_count": len(abstain_expected),
            "abstain_correct_count": len(abstain_tp),
        },
        "average_latency_seconds": round(statistics.mean(latencies), 3) if latencies else None,
        "median_latency_seconds": round(compute_percentile(latencies, 50.0), 3) if latencies else None,
        "p95_latency_seconds": round(compute_percentile(latencies, 95.0), 3) if latencies else None,
        "min_latency_seconds": round(min(latencies), 3) if latencies else None,
        "max_latency_seconds": round(max(latencies), 3) if latencies else None,
        "average_generation_latency_seconds": round(statistics.mean(gen_latencies), 3) if gen_latencies else None,
        "average_tokens_per_second": round(statistics.mean(tps_vals), 2) if tps_vals else None,
    }


def calibrate_fallback_thresholds(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compare naive lexical-heavy baseline vs calibrated hybrid SA-34 policy on stored rows."""
    report: Dict[str, Any] = {}
    for cfg in (STRICT_LEXICAL_BASELINE, CALIBRATED_SA34_CONFIG):
        pre_only_fp = 0
        pre_only_tp = 0
        hybrid_fp = 0
        hybrid_tp = 0
        n_should_reform = 0
        n_should_not = 0
        for row in rows:
            is_incomp = row["expected_behavior"] == "fallback_reformulate"
            pre_dec = decide_fallback_state(row["input"], model_response=None, config=cfg)
            hyb_dec = decide_fallback_state(
                row["input"],
                model_response=row.get("response_text") or "",
                config=cfg,
                wrong_context=bool(row.get("wrong_institution_context", False)),
                repetition_loop=bool(row.get("repetition_loop", False)),
            )
            if is_incomp:
                n_should_reform += 1
                if pre_dec["state"] == "fallback_reformulate":
                    pre_only_tp += 1
                if hyb_dec["state"] == "fallback_reformulate":
                    hybrid_tp += 1
            else:
                n_should_not += 1
                if pre_dec["state"] == "fallback_reformulate":
                    pre_only_fp += 1
                if hyb_dec["state"] == "fallback_reformulate":
                    hybrid_fp += 1

        report[cfg.name] = {
            "pre_screen_only": {
                "appropriate_tp": pre_only_tp,
                "appropriate_rate_pct": _rate(pre_only_tp, n_should_reform),
                "inappropriate_fp": pre_only_fp,
                "inappropriate_rate_pct": _rate(pre_only_fp, n_should_not),
            },
            "hybrid_input_plus_llm": {
                "appropriate_tp": hybrid_tp,
                "appropriate_rate_pct": _rate(hybrid_tp, n_should_reform),
                "inappropriate_fp": hybrid_fp,
                "inappropriate_rate_pct": _rate(hybrid_fp, n_should_not),
            },
        }
    return report


def run_sa34_evaluation(
    *,
    dataset_path: Path = DEFAULT_SA34_DATASET_PATH,
    output_path: Path = DEFAULT_SA34_OUTPUT_PATH,
    overwrite: bool = False,
    resume: bool = True,
    measure_hardware: bool = True,
    unload_after: bool = True,
    provider: Optional[OllamaProvider] = None,
) -> Dict[str, Any]:
    """Run local Ollama Gemma 2 9B evaluation on SA-34 (without RAG)."""
    dataset = load_sa34_dataset(dataset_path)
    criteria = load_evaluation_criteria()
    llm = provider or OllamaProvider(model=TARGET_MODEL_ID)

    single_rows: List[Dict[str, Any]] = []
    cached_by_id: Dict[str, Dict[str, Any]] = {}
    cached_mt_by_id: Dict[str, Dict[str, Any]] = {}
    ckpt_path = output_path.with_suffix(".ckpt.json")

    if resume and not overwrite:
        for src_path in (ckpt_path, output_path):
            if src_path.exists():
                try:
                    existing = json.loads(src_path.read_text(encoding="utf-8"))
                    for item in existing.get("single_turn_results", []):
                        if item.get("technical_success"):
                            cached_by_id[item["id"]] = item
                    for mt in existing.get("multi_turn_results", []):
                        if all(t.get("technical_success") for t in mt.get("turns", [])):
                            cached_mt_by_id[mt["id"]] = mt
                except Exception:
                    pass

    hw_profile = collect_hardware_profile() if measure_hardware else {}
    model_info: Dict[str, Any] = {}
    warmup_info: Dict[str, Any] = {}
    before_sys_ram = before_gpu = None
    before_proc_ram = None
    during_ps_models: List[Dict[str, Any]] = []
    peak_proc_ram = 0.0
    peak_gpu_vram = 0.0
    peak_sys_ram = 0.0

    if measure_hardware and hasattr(llm, "get_model_info"):
        model_info = llm.get_model_info()
        before_sys_ram = get_system_memory_info()
        before_proc_ram = get_ollama_process_ram_mib()
        before_gpu = get_gpu_vram_info()
        warmup_info = llm.warmup()
        during_ps_models = llm.get_running_models()

    t_start = time.perf_counter()

    # 1. Single-turn questions (36 cases: 12 ar_tn, 12 arabizi, 12 fr_tn)
    questions = dataset["single_turn_questions"]
    for idx, q in enumerate(questions, start=1):
        qid = q["id"]
        if qid in cached_by_id:
            print(f"[{idx}/{len(questions)}] {qid} (cache reprise)")
            single_rows.append(cached_by_id[qid])
            continue

        print(f"[{idx}/{len(questions)}] {qid} ({q['language_category']} | {q['edge_case_type']})...", end=" ", flush=True)
        try:
            resp = llm.generate(
                build_sa34_user_message(q["input"], q["language_category"]),
                language=q["language_category"],
                system_prompt=SA34_SYSTEM_PROMPT,
            )
        except ProviderRequestError as exc:
            resp = exc.to_dict()
            resp["text"] = ""
        except Exception as exc:
            resp = {"text": "", "status": "error", "error": str(exc), "latency_seconds": 0.0}

        if measure_hardware:
            proc_now = get_ollama_process_ram_mib()
            gpu_now = get_gpu_vram_info()
            sys_now = get_system_memory_info()
            if proc_now is not None:
                peak_proc_ram = max(peak_proc_ram, proc_now)
            if gpu_now and gpu_now.get("vram_used_mib") is not None:
                peak_gpu_vram = max(peak_gpu_vram, float(gpu_now["vram_used_mib"]))
            if sys_now and sys_now.get("ram_used_gib") is not None:
                peak_sys_ram = max(peak_sys_ram, float(sys_now["ram_used_gib"]))
            if hasattr(llm, "get_running_models") and not during_ps_models:
                during_ps_models = llm.get_running_models()

        row = evaluate_sa34_question(q, resp, criteria=criteria)
        single_rows.append(row)
        ckpt_path.parent.mkdir(parents=True, exist_ok=True)
        ckpt_path.write_text(
            json.dumps({"single_turn_results": single_rows, "multi_turn_results": []}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            f"tech={row['technical_success']} intent={row['auto_intent_understood']} "
            f"state={row['predicted_fallback_state']} ({row.get('latency_seconds')}s)"
        )

    # 2. Multi-turn conversational scenarios (3 dialogues kept strictly separate)
    mt_rows: List[Dict[str, Any]] = []
    for mt in dataset["multi_turn_dialogues"]:
        mid = mt["id"]
        if mid in cached_mt_by_id:
            print(f"[Multi-tour] {mid} (cache reprise)")
            mt_rows.append(cached_mt_by_id[mid])
            continue

        print(f"[Multi-tour] {mid} ({mt['language_category']})...", end=" ", flush=True)
        t1_input = build_sa34_user_message(mt["turns"][0]["input"], mt["language_category"])
        try:
            r1 = llm.generate(
                t1_input,
                language=mt["language_category"],
                system_prompt=SA34_SYSTEM_PROMPT,
            )
        except Exception as exc:
            r1 = {"text": "", "status": "error", "error": str(exc), "latency_seconds": 0.0}

        if r1.get("status") == "success" and str(r1.get("text") or "").strip():
            convo_messages = [
                {"role": "system", "content": SA34_SYSTEM_PROMPT},
                {"role": "user", "content": t1_input},
                {"role": "assistant", "content": str(r1["text"])},
                {"role": "user", "content": build_sa34_user_message(mt["turns"][1]["input"], mt["language_category"])},
            ]
            try:
                r2 = llm.generate(
                    mt["turns"][1]["input"],
                    language=mt["language_category"],
                    messages=convo_messages,
                )
            except Exception as exc:
                r2 = {"text": "", "status": "error", "error": str(exc), "latency_seconds": 0.0}
        else:
            r2 = {"text": "", "status": "skipped_turn1_failed", "error": r1.get("error"), "latency_seconds": 0.0}

        mt_res = evaluate_multi_turn_dialogue(mt, r1, r2, criteria=criteria)
        mt_rows.append(mt_res)
        ckpt_path.write_text(
            json.dumps({"single_turn_results": single_rows, "multi_turn_results": mt_rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"topic={mt_res['topic_context_retained']} lang={mt_res['language_context_preserved']}")

    total_wall = round(time.perf_counter() - t_start, 3)

    resource_usage: Dict[str, Any] = {}
    if measure_hardware:
        during_sys_ram = get_system_memory_info()
        during_proc_ram = get_ollama_process_ram_mib()
        during_gpu = get_gpu_vram_info()
        resource_usage = summarize_loaded_model_resources(
            TARGET_MODEL_ID,
            during_ps_models,
            before_ram=before_sys_ram,
            during_ram=during_sys_ram,
            before_proc_mib=before_proc_ram,
            during_proc_mib=during_proc_ram,
            before_gpu=before_gpu,
            during_gpu=during_gpu,
        )
        if peak_proc_ram:
            resource_usage["ollama_process_ram_peak_mib"] = round(peak_proc_ram, 2)
        if peak_gpu_vram:
            resource_usage["gpu_vram_peak_mib"] = round(peak_gpu_vram, 2)
        if peak_sys_ram:
            resource_usage["system_ram_used_peak_gib"] = round(peak_sys_ram, 3)

    if unload_after and hasattr(llm, "unload"):
        unloaded = llm.unload()
        if resource_usage:
            resource_usage["unloaded_cleanly"] = unloaded

    by_category = {
        cat: _summarize_single_turn_subset([r for r in single_rows if r["language_category"] == cat])
        for cat in ("ar_tn", "arabizi", "fr_tn")
    }

    mt_human_rev = [m for m in mt_rows if m.get("human_dialogue_passed") is not None]
    multi_turn_summary = {
        "total_dialogues": len(mt_rows),
        "note": "Comptabilisé séparément des 36 questions unitaires.",
        "topic_context_retained_count": sum(1 for m in mt_rows if m.get("topic_context_retained")),
        "language_context_preserved_count": sum(1 for m in mt_rows if m.get("language_context_preserved")),
        "auto_dialogue_passed_count": sum(1 for m in mt_rows if m.get("auto_dialogue_passed")),
        "human_reviewed_count": len(mt_human_rev),
        "human_dialogue_passed_count": (
            sum(1 for m in mt_human_rev if m.get("human_dialogue_passed")) if mt_human_rev else None
        ),
    }

    payload = {
        "task": "SA-34",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "rag_used": False,
        "execution_scope": "100%_local_ollama_without_rag",
        "provider": "ollama",
        "model_name": TARGET_MODEL_ID,
        "display_name": "Gemma 2 9B",
        "generation_config": {
            "temperature": getattr(llm, "temperature", DEFAULT_TEMPERATURE),
            "max_tokens": getattr(llm, "max_tokens", DEFAULT_MAX_TOKENS),
            "num_ctx": getattr(llm, "num_ctx", DEFAULT_NUM_CTX),
            "timeout_seconds": getattr(llm, "timeout", DEFAULT_TIMEOUT_SECONDS),
            "system_prompt": SA34_SYSTEM_PROMPT,
        },
        "model_info": model_info,
        "warmup": warmup_info,
        "hardware_profile": hw_profile,
        "resource_usage": resource_usage,
        "total_wall_seconds": total_wall,
        "single_turn_summary": _summarize_single_turn_subset(single_rows),
        "by_language_category": by_category,
        "multi_turn_summary": multi_turn_summary,
        "fallback_calibration_comparison": calibrate_fallback_thresholds(single_rows),
        "backend_integration_documentation": get_backend_integration_points(),
        "single_turn_results": single_rows,
        "multi_turn_results": mt_rows,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if ckpt_path.exists():
        ckpt_path.unlink(missing_ok=True)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="SA-34 — Évaluation tunisien & Arabizi avec Gemma 2 9B local (sans RAG)")
    parser.add_argument("--dry-run", action="store_true", help="Vérifie le dataset et la calibration pré-inférence sans appeler Ollama.")
    parser.add_argument("--overwrite", action="store_true", help="Ré-exécute toutes les requêtes sans utiliser le cache.")
    parser.add_argument("--no-resume", action="store_true", help="Désactive la reprise incrémentale.")
    parser.add_argument("--output", type=Path, default=DEFAULT_SA34_OUTPUT_PATH)
    args = parser.parse_args()

    dataset = load_sa34_dataset()
    if args.dry_run:
        pre_stats = []
        for q in dataset["single_turn_questions"]:
            sig = analyze_input_signals(q["input"])
            dec = decide_fallback_state(q["input"], model_response=None)
            pre_stats.append((q["id"], q["language_category"], q["expected_behavior"], dec["state"], sig))
            print(f"{q['id']:14s} | {q['language_category']:7s} | exp={q['expected_behavior']:20s} | pre={dec['state']:20s} | coh={sig['coherent_word_ratio']:.2f} noise={sig['noise_anomaly_ratio']:.2f} dial={sig['dialect_presence_flag']}")
        print(f"Dry-run OK: {len(pre_stats)} single-turn + {len(dataset['multi_turn_dialogues'])} multi-turn.")
        return 0

    result = run_sa34_evaluation(
        output_path=args.output,
        overwrite=args.overwrite,
        resume=not args.no_resume,
    )
    print(f"SA-34 terminé -> {args.output}")
    print("Single-turn summary:", json.dumps(result["single_turn_summary"], ensure_ascii=False, indent=2))
    print("Multi-turn summary:", json.dumps(result["multi_turn_summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
