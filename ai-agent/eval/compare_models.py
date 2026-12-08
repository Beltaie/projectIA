#!/usr/bin/env python3
"""
SA-33 Official 5-Model Local Comparison & Visualization Generator.

Compares strictly the 5 local Ollama models specified for SA-33:
1. qwen2.5-coder:14b
2. llama3.1:latest
3. mistral-nemo:latest
4. gemma2:latest
5. llama3.2-vision:latest

Historical Gemini and baseline mock reports are preserved on disk as history
and are explicitly excluded from the official 5-model local comparison.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from config import LOCAL_MODEL_SPECS, RESULTS_DIR, LocalModelSpec

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load_local_model_reports() -> List[Dict[str, Any]]:
    """Load strictly the 5 local Ollama model JSON results."""
    reports: List[Dict[str, Any]] = []
    for spec in LOCAL_MODEL_SPECS:
        path = RESULTS_DIR / spec.output_filename
        if not path.is_file() or path.stat().st_size == 0:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("provider") != "ollama":
            continue
        data["_source_file"] = str(path.relative_to(EVAL_DIR)).replace("\\", "/")
        data["_spec"] = spec
        reports.append(data)
    return reports


def compute_composite_compromise_score(row: Dict[str, Any]) -> Optional[float]:
    """
    Balanced SmartCampus AI compromise score combining:
    - Objective quality (45%)
    - Reliability / success rate (20%)
    - Anti-hallucination safety (15%)
    - Speed / low latency (10%, normalized 0..100 for 2s..120s)
    - Resource efficiency (10%, lower RAM+VRAM footprint relative to 16 GiB)
    Returns None when a model could not be evaluated (0 successful responses).
    """
    if not row.get("successful_questions"):
        return None
    avg_score = row.get("average_score") or 0.0
    success_rate = row.get("success_rate_percentage") or 0.0
    hall_rate = row.get("hallucination_rate_percentage")
    hall_comp = max(0.0, 100.0 - (hall_rate if hall_rate is not None else 100.0))

    avg_lat = row.get("average_latency_seconds")
    if avg_lat is None:
        speed_comp = 0.0
    else:
        speed_comp = max(0.0, min(100.0, (120.0 - float(avg_lat)) / 115.0 * 100.0))

    footprint_gib = (row.get("ollama_ps_total_mib") or 9216.0) / 1024.0
    resource_comp = max(0.0, min(100.0, (12.0 - footprint_gib) / 8.0 * 100.0))

    return round(
        0.45 * avg_score
        + 0.20 * success_rate
        + 0.15 * hall_comp
        + 0.10 * speed_comp
        + 0.10 * resource_comp,
        2,
    )


def build_comparison_summary(reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for r in reports:
        spec: LocalModelSpec = r["_spec"]
        lang_bd = r.get("language_breakdown") or {}
        res_usage = r.get("resource_usage") or {}
        model_info = r.get("model_info") or {}
        warmup = r.get("warmup") or {}
        human_val = r.get("human_validation_summary") or {}

        succ_q = int(r.get("successful_questions", 0) or 0)
        is_evaluated = succ_q > 0
        row = {
            "model_id": r.get("model_name", spec.model_id),
            "display_name": spec.display_name,
            "nominal_size": spec.nominal_size_label,
            "evaluation_status": "evaluated" if is_evaluated else "not_evaluated_load_error",
            "disk_size_gb": model_info.get("size_gb"),
            "disk_size_gib": model_info.get("size_gib"),
            "quantization": model_info.get("quantization_level"),
            "parameter_size": model_info.get("parameter_size"),
            "source_file": r.get("_source_file"),
            "total_questions": r.get("total_questions", 0),
            "executed_questions": r.get("executed_questions", 0),
            "successful_questions": succ_q,
            "failed_questions": r.get("failed_questions", 0),
            "execution_rate_percentage": r.get("execution_rate_percentage", 0.0),
            "success_rate_percentage": r.get("success_rate_percentage", 0.0),
            "error_rate_percentage": r.get("error_rate_percentage", 0.0),
            "passed": r.get("passed") if is_evaluated else None,
            "pass_rate_percentage": r.get("pass_rate_percentage") if is_evaluated else None,
            "pass_rate_among_successful_percentage": r.get("pass_rate_among_successful_percentage") if is_evaluated else None,
            "human_verified_passed": human_val.get("human_verified_passed_count") if is_evaluated else None,
            "human_verified_pass_rate_percentage": human_val.get("human_verified_pass_rate_percentage") if is_evaluated else None,
            "average_score": r.get("average_score"),
            "legacy_keyword_average_score": r.get("legacy_keyword_average_score"),
            "hallucination_count": r.get("hallucination_count") if is_evaluated else None,
            "hallucination_rate_percentage": r.get("hallucination_rate_percentage"),
            "wrong_context_count": r.get("wrong_context_count") if is_evaluated else None,
            "unavailable_acknowledged_count": r.get("unavailable_acknowledged_count") if is_evaluated else None,
            "fr_score": (lang_bd.get("fr") or {}).get("average_score"),
            "ar_tn_score": (lang_bd.get("ar_tn") or {}).get("average_score"),
            "arabizi_score": (lang_bd.get("arabizi") or {}).get("average_score"),
            "average_latency_seconds": r.get("average_latency_seconds"),
            "p50_latency_seconds": r.get("p50_latency_seconds"),
            "p95_latency_seconds": r.get("p95_latency_seconds"),
            "min_latency_seconds": r.get("min_latency_seconds"),
            "max_latency_seconds": r.get("max_latency_seconds"),
            "average_generation_latency_seconds": r.get("average_generation_latency_seconds"),
            "cold_load_seconds": warmup.get("load_duration_seconds") or warmup.get("wall_seconds") if is_evaluated else None,
            "average_tokens_per_second": r.get("average_tokens_per_second"),
            "aggregate_tokens_per_second": r.get("aggregate_tokens_per_second"),
            "total_prompt_tokens": r.get("total_prompt_tokens"),
            "total_completion_tokens": r.get("total_completion_tokens"),
            "total_tokens": r.get("total_tokens"),
            "execution_mode": res_usage.get("execution_mode") if is_evaluated else "Non chargé (échec HTTP 500)",
            "gpu_offload_percentage": res_usage.get("gpu_offload_percentage"),
            "ollama_ps_total_mib": res_usage.get("ollama_ps_total_mib"),
            "ollama_ps_ram_mib": res_usage.get("ollama_ps_ram_mib"),
            "ollama_ps_vram_mib": res_usage.get("ollama_ps_vram_mib"),
            "ollama_process_ram_peak_mib": res_usage.get("ollama_process_ram_peak_mib") if is_evaluated else None,
            "ollama_process_ram_delta_mib": (
                res_usage.get("ollama_process_ram_peak_delta_mib")
                if is_evaluated and res_usage.get("ollama_process_ram_peak_delta_mib") is not None
                else (res_usage.get("ollama_process_ram_delta_mib") if is_evaluated else None)
            ),
            "gpu_vram_peak_mib": res_usage.get("gpu_vram_peak_mib") if is_evaluated else None,
            "gpu_vram_peak_delta_mib": res_usage.get("gpu_vram_peak_delta_mib") if is_evaluated else None,
            "truncated_responses": r.get("truncated_responses", 0) if is_evaluated else None,
        }
        row["composite_compromise_score"] = compute_composite_compromise_score(row)
        rows.append(row)

    active = [r for r in rows if r["successful_questions"] > 0]

    def _pick(key: str, reverse: bool = True) -> Optional[Dict[str, Any]]:
        valid = [c for c in active if c.get(key) is not None]
        if not valid:
            return None
        return sorted(valid, key=lambda x: x[key], reverse=reverse)[0]

    winners = {
        "most_accurate": _pick("average_score", reverse=True),
        "fastest_latency": _pick("average_latency_seconds", reverse=False),
        "fastest_tps": _pick("average_tokens_per_second", reverse=True),
        "most_resource_efficient": _pick("ollama_ps_total_mib", reverse=False),
        "best_fr": _pick("fr_score", reverse=True),
        "best_ar_tn": _pick("ar_tn_score", reverse=True),
        "best_arabizi": _pick("arabizi_score", reverse=True),
        "best_overall_compromise": _pick("composite_compromise_score", reverse=True),
    }

    return {
        "scope": "5_local_ollama_models_only",
        "excluded_history": ["results/gemini_3_5_flash.json", "benchmark_report.json"],
        "models_evaluated": len(rows),
        "models": rows,
        "winners": {
            k: (
                {
                    "display_name": v["display_name"],
                    "model_id": v["model_id"],
                    "value": (
                        v["average_score"] if k == "most_accurate" else
                        v["average_latency_seconds"] if k == "fastest_latency" else
                        v["average_tokens_per_second"] if k == "fastest_tps" else
                        v["ollama_ps_total_mib"] if k == "most_resource_efficient" else
                        v["fr_score"] if k == "best_fr" else
                        v["ar_tn_score"] if k == "best_ar_tn" else
                        v["arabizi_score"] if k == "best_arabizi" else
                        v["composite_compromise_score"]
                    ),
                }
                if v
                else None
            )
            for k, v in winners.items()
        },
    }


def render_markdown_table(summary: Dict[str, Any]) -> str:
    lines = [
        "| Modèle | Statut | Qualité obj. (/100) | Validé auto | Validé humain | Latence moy. (s) | Médiane P50 (s) | P95 (s) | Latence max (s) | Tokens/sec | RAM offload (MiB) | VRAM (MiB) | Taux d'exécution |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in summary.get("models", []):
        if m.get("evaluation_status") != "evaluated":
            exec_r = f"{m['execution_rate_percentage']}% ({m['executed_questions']}/{m['total_questions']})"
            lines.append(
                f"| {m['display_name']} (`{m['model_id']}`) | Non évalué (HTTP 500 `mllama`) | "
                f"Non évalué | Non évalué | Non évalué | Non évalué | Non évalué | Non évalué | "
                f"Non évalué | Non évalué | Non évalué | Non évalué | {exec_r} |"
            )
            continue
        q = f"{m['average_score']:.2f}" if m["average_score"] is not None else "N/A"
        pa = f"{m['pass_rate_percentage']}% ({m['passed']}/{m['total_questions']})"
        ph = f"{m['human_verified_pass_rate_percentage']}% ({m['human_verified_passed']}/{m['total_questions']})"
        lat = f"{m['average_latency_seconds']:.2f}" if m["average_latency_seconds"] is not None else "N/A"
        p50 = f"{m['p50_latency_seconds']:.2f}" if m["p50_latency_seconds"] is not None else "N/A"
        p95 = f"{m['p95_latency_seconds']:.2f}" if m["p95_latency_seconds"] is not None else "N/A"
        mx = f"{m['max_latency_seconds']:.2f}" if m["max_latency_seconds"] is not None else "N/A"
        tps = f"{m['average_tokens_per_second']:.2f}" if m["average_tokens_per_second"] is not None else "N/A"
        ram = f"{m['ollama_ps_ram_mib']:.0f}" if m["ollama_ps_ram_mib"] is not None else "N/A"
        vram = f"{m['ollama_ps_vram_mib']:.0f}" if m["ollama_ps_vram_mib"] is not None else "N/A"
        sr = f"{m['execution_rate_percentage']}% ({m['executed_questions']}/{m['total_questions']})"
        lines.append(
            f"| {m['display_name']} (`{m['model_id']}`) | Évalué | {q} | {pa} | {ph} | {lat} | {p50} | {p95} | {mx} | {tps} | {ram} | {vram} | {sr} |"
        )
    return "\n".join(lines)


def generate_all_charts(summary: Dict[str, Any], out_dir: Path) -> List[Path]:
    """Generate the 7 comparative charts strictly from verified local JSON outputs."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    out_dir.mkdir(parents=True, exist_ok=True)
    models = summary.get("models", [])
    if not models:
        return []

    labels = [m["display_name"].replace(" ", "\n", 2) for m in models]
    x = np.arange(len(labels))
    charts: List[Path] = []

    def _annotate(
        ax,
        bars,
        fmt: str = "{:.1f}",
        availability: Optional[List[bool]] = None,
        show_na_label: bool = True,
        center_na_x: Optional[Any] = None,
    ):
        for idx, bar in enumerate(bars):
            h = bar.get_height()
            if availability is not None and not availability[idx]:
                bar.set_alpha(0.25)
                bar.set_hatch("//")
                if not show_na_label:
                    continue
                pos_x = center_na_x[idx] if center_na_x is not None else (bar.get_x() + bar.get_width() / 2)
                txt = "Non évalué\n(HTTP 500)"
            else:
                pos_x = bar.get_x() + bar.get_width() / 2
                txt = fmt.format(h)
            ax.annotate(
                txt,
                (pos_x, h),
                ha="center",
                va="bottom",
                fontsize=7.5,
            )

    avail = [m.get("successful_questions", 0) > 0 for m in models]

    # 1. Average score (Objective vs Legacy)
    fig, ax = plt.subplots(figsize=(9.5, 5.2))
    w = 0.36
    obj_s = [m["average_score"] or 0.0 for m in models]
    leg_s = [m["legacy_keyword_average_score"] or 0.0 for m in models]
    b1 = ax.bar(x - w / 2, obj_s, w, label="Score objectif SA-33", color="#2563eb")
    b2 = ax.bar(x + w / 2, leg_s, w, label="Score legacy (mots-clés)", color="#94a3b8")
    ax.set_ylabel("Score moyen (/100)")
    ax.set_title("1. Qualité moyenne par modèle (Objectif SA-33 vs Legacy)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylim(0, 115)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b1, "{:.1f}", avail, show_na_label=True, center_na_x=x)
    _annotate(ax, b2, "{:.1f}", avail, show_na_label=False)
    fig.tight_layout()
    p1 = out_dir / "1_average_score.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    charts.append(p1)

    # 2. Average latency, median P50 & P95
    fig, ax = plt.subplots(figsize=(10, 5.2))
    avg_l = [m["average_latency_seconds"] or 0.0 for m in models]
    p50_l = [m["p50_latency_seconds"] or 0.0 for m in models]
    p95_l = [m["p95_latency_seconds"] or 0.0 for m in models]
    w3_lat = 0.25
    b1 = ax.bar(x - w3_lat, avg_l, w3_lat, label="Latence moyenne (s)", color="#0d9488")
    b2 = ax.bar(x, p50_l, w3_lat, label="Médiane P50 (s)", color="#0284c7")
    b3 = ax.bar(x + w3_lat, p95_l, w3_lat, label="Latence P95 (s)", color="#f59e0b")
    ax.set_ylabel("Temps de réponse (secondes)")
    ax.set_title("2. Latence moyenne, médiane P50 et P95 par modèle (requêtes réussies)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b1, "{:.1f}s", avail, show_na_label=False)
    _annotate(ax, b2, "{:.1f}s", avail, show_na_label=True, center_na_x=x)
    _annotate(ax, b3, "{:.1f}s", avail, show_na_label=False)
    fig.tight_layout()
    p2 = out_dir / "2_average_latency.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    charts.append(p2)

    # 3. Generation speed (tokens/sec)
    fig, ax = plt.subplots(figsize=(9.5, 5.2))
    tps_avg = [m["average_tokens_per_second"] or 0.0 for m in models]
    b1 = ax.bar(x, tps_avg, 0.5, color="#7c3aed")
    ax.set_ylabel("Tokens / seconde (eval_count / eval_duration)")
    ax.set_title("3. Vitesse de génération par modèle (tokens/sec)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b1, "{:.2f}", avail, show_na_label=True, center_na_x=x)
    fig.tight_layout()
    p3 = out_dir / "3_tokens_per_second.png"
    fig.savefig(p3, dpi=150)
    plt.close(fig)
    charts.append(p3)

    # 4. Quality by language
    fig, ax = plt.subplots(figsize=(10, 5.2))
    w3 = 0.25
    fr_s = [m["fr_score"] or 0.0 for m in models]
    ar_s = [m["ar_tn_score"] or 0.0 for m in models]
    ab_s = [m["arabizi_score"] or 0.0 for m in models]
    b_fr = ax.bar(x - w3, fr_s, w3, label="Français (fr)", color="#1d4ed8")
    b_ar = ax.bar(x, ar_s, w3, label="Arabe tunisien (ar_tn)", color="#059669")
    b_ab = ax.bar(x + w3, ab_s, w3, label="Arabizi", color="#9333ea")
    ax.set_ylabel("Score objectif (/100)")
    ax.set_title("4. Performance linguistique par modèle (FR / Arabe tunisien / Arabizi)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylim(0, 118)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b_fr, "{:.0f}", avail, show_na_label=False)
    _annotate(ax, b_ar, "{:.0f}", avail, show_na_label=True, center_na_x=x)
    _annotate(ax, b_ab, "{:.0f}", avail, show_na_label=False)
    fig.tight_layout()
    p4 = out_dir / "4_quality_by_language.png"
    fig.savefig(p4, dpi=150)
    plt.close(fig)
    charts.append(p4)

    # 5. RAM usage
    fig, ax = plt.subplots(figsize=(9.5, 5.2))
    ram_offload = [m["ollama_ps_ram_mib"] or 0.0 for m in models]
    proc_peak = [m["ollama_process_ram_peak_mib"] or 0.0 for m in models]
    b1 = ax.bar(x - w / 2, ram_offload, w, label="Offload CPU Ollama (/api/ps)", color="#0284c7")
    b2 = ax.bar(x + w / 2, proc_peak, w, label="Working Set pic processus ollama*", color="#64748b")
    ax.set_ylabel("Mémoire RAM (MiB)")
    ax.set_title("5. Consommation RAM par modèle")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b1, "{:.0f}", avail, show_na_label=True, center_na_x=x)
    _annotate(ax, b2, "{:.0f}", avail, show_na_label=False)
    fig.tight_layout()
    p5 = out_dir / "5_ram_usage.png"
    fig.savefig(p5, dpi=150)
    plt.close(fig)
    charts.append(p5)

    # 6. VRAM usage
    fig, ax = plt.subplots(figsize=(9.5, 5.2))
    vram_ps = [m["ollama_ps_vram_mib"] or 0.0 for m in models]
    vram_gpu = [m["gpu_vram_peak_mib"] or 0.0 for m in models]
    b1 = ax.bar(x - w / 2, vram_ps, w, label="Allocation modèle VRAM (/api/ps)", color="#16a34a")
    b2 = ax.bar(x + w / 2, vram_gpu, w, label="VRAM GPU pic (nvidia-smi)", color="#84cc16")
    ax.axhline(4096, color="#dc2626", linestyle="--", linewidth=1, label="Limite VRAM GTX 1650 Ti (4096 MiB)")
    ax.set_ylabel("Mémoire VRAM (MiB)")
    ax.set_title("6. Consommation VRAM GPU par modèle")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b1, "{:.0f}", avail, show_na_label=True, center_na_x=x)
    _annotate(ax, b2, "{:.0f}", avail, show_na_label=False)
    fig.tight_layout()
    p6 = out_dir / "6_vram_usage.png"
    fig.savefig(p6, dpi=150)
    plt.close(fig)
    charts.append(p6)

    # 7. Execution rate, technical error rate & hallucination rate
    fig, ax = plt.subplots(figsize=(10, 5.2))
    succ_r = [m["success_rate_percentage"] or 0.0 for m in models]
    err_r = [m["error_rate_percentage"] or 0.0 for m in models]
    hall_r = [m["hallucination_rate_percentage"] or 0.0 for m in models]
    b1 = ax.bar(x - w3, succ_r, w3, label="Taux d'exécution réussie (%)", color="#16a34a")
    b2 = ax.bar(x, err_r, w3, label="Taux d'erreur technique (%)", color="#dc2626")
    b3 = ax.bar(x + w3, hall_r, w3, label="Taux d'hallucination (%)", color="#ea580c")
    ax.set_ylabel("Pourcentage (%)")
    ax.set_title("7. Fiabilité : Taux d'exécution, d'erreur technique et d'hallucination")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylim(0, 118)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    _annotate(ax, b1, "{:.1f}%")
    _annotate(ax, b2, "{:.1f}%")
    _annotate(ax, b3, "{:.1f}%", avail)
    fig.tight_layout()
    p7 = out_dir / "7_success_and_error_rate.png"
    fig.savefig(p7, dpi=150)
    plt.close(fig)
    charts.append(p7)

    return charts


def run_comparison() -> Dict[str, Any]:
    reports = load_local_model_reports()
    summary = build_comparison_summary(reports)

    comp_dir = RESULTS_DIR / "comparison"
    comp_dir.mkdir(parents=True, exist_ok=True)

    charts = generate_all_charts(summary, comp_dir)
    summary["generated_charts"] = [str(c.relative_to(EVAL_DIR)).replace("\\", "/") for c in charts]

    (comp_dir / "comparison_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    md_table = render_markdown_table(summary)
    (comp_dir / "comparison_table.md").write_text(md_table + "\n", encoding="utf-8")

    print(f"Comparaison locale terminée : {summary['models_evaluated']}/5 modèles locaux analysés.")
    print(md_table)
    return summary


if __name__ == "__main__":
    run_comparison()

