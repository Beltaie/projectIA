#!/usr/bin/env python3
"""Generate SA-34 category summaries and comparison PNG charts (`ar_tn`, `arabizi`, `fr_tn`)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from evaluate_sa34_dialect import (
    DEFAULT_SA34_OUTPUT_PATH,
    _summarize_single_turn_subset,
    calibrate_fallback_thresholds,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SA34_CHARTS_DIR = EVAL_DIR / "results" / "sa34"

CATEGORY_LABELS = {
    "ar_tn": "Arabe tunisien\n(ar_tn, n=12)",
    "arabizi": "Arabizi\n(arabizi, n=12)",
    "fr_tn": "Mélange FR/Tunisien\n(fr_tn, n=12)",
}


def refresh_sa34_summaries(data: Dict[str, Any]) -> Dict[str, Any]:
    """Recompute all aggregate summaries from single_turn_results & multi_turn_results."""
    single_rows = data["single_turn_results"]
    mt_rows = data["multi_turn_results"]

    data["single_turn_summary"] = _summarize_single_turn_subset(single_rows)
    data["by_language_category"] = {
        cat: _summarize_single_turn_subset([r for r in single_rows if r["language_category"] == cat])
        for cat in ("ar_tn", "arabizi", "fr_tn")
    }
    data["fallback_calibration_comparison"] = calibrate_fallback_thresholds(single_rows)

    mt_human = [m for m in mt_rows if m.get("human_dialogue_passed") is not None]
    data["multi_turn_summary"] = {
        "total_dialogues": len(mt_rows),
        "note": "Comptabilisé séparément des 36 questions unitaires.",
        "topic_context_retained_count": sum(1 for m in mt_rows if m.get("topic_context_retained")),
        "language_context_preserved_count": sum(1 for m in mt_rows if m.get("language_context_preserved")),
        "auto_dialogue_passed_count": sum(1 for m in mt_rows if m.get("auto_dialogue_passed")),
        "human_reviewed_count": len(mt_human),
        "human_dialogue_passed_count": (
            sum(1 for m in mt_human if m.get("human_dialogue_passed")) if mt_human else None
        ),
    }
    return data


def _annotate_bars(ax: plt.Axes, bars: Any, fmt: str = "{:.1f}%") -> None:
    for bar in bars:
        val = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            val + 1.5,
            fmt.format(val),
            ha="center",
            va="bottom",
            fontsize=8.5,
        )


def generate_sa34_charts(data: Dict[str, Any], out_dir: Path = SA34_CHARTS_DIR) -> List[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cats = ["ar_tn", "arabizi", "fr_tn"]
    labels = [CATEGORY_LABELS[c] for c in cats]
    by_cat = data["by_language_category"]
    x = list(range(len(cats)))
    charts: List[str] = []

    # 1. Execution vs Comprehension vs Human-Validated Quality
    fig, ax = plt.subplots(figsize=(10, 5.4), dpi=140)
    w = 0.21
    tech_rates = [by_cat[c]["technical_execution_rate_percentage"] or 0.0 for c in cats]
    auto_comp = [by_cat[c]["auto_intent_comprehension_rate_percentage"] or 0.0 for c in cats]
    hum_comp = [
        by_cat[c]["human_validation"]["human_intent_comprehension_rate_percentage"]
        if by_cat[c]["human_validation"]["human_intent_comprehension_rate_percentage"] is not None
        else (by_cat[c]["auto_intent_comprehension_rate_percentage"] or 0.0)
        for c in cats
    ]
    hum_qual = [
        by_cat[c]["human_validation"]["human_quality_pass_rate_percentage"]
        if by_cat[c]["human_validation"]["human_quality_pass_rate_percentage"] is not None
        else (by_cat[c]["auto_quality_pass_rate_percentage"] or 0.0)
        for c in cats
    ]

    b1 = ax.bar([i - 1.5 * w for i in x], tech_rates, width=w, color="#64748b", label="Succès technique Ollama (%)")
    b2 = ax.bar([i - 0.5 * w for i in x], auto_comp, width=w, color="#2563eb", label="Compréhension d'intention auto (%)")
    b3 = ax.bar([i + 0.5 * w for i in x], hum_comp, width=w, color="#0ea5e9", label="Compréhension validée humain (%)")
    b4 = ax.bar([i + 1.5 * w for i in x], hum_qual, width=w, color="#16a34a", label="Qualité réelle validée humain (%)")
    for bars in (b1, b2, b3, b4):
        _annotate_bars(ax, bars, "{:.1f}%")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 138)
    ax.set_ylabel("Pourcentage (%)")
    ax.set_title("SA-34 (Gemma 2 9B, sans RAG) : Exécution technique vs Compréhension vs Qualité")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(loc="upper center", ncol=2, fontsize=8.5, frameon=True)
    fig.tight_layout()
    p1 = out_dir / "1_comprehension_and_quality_by_category.png"
    fig.savefig(p1)
    plt.close(fig)
    charts.append(p1.name)

    # 2. Terms preservation, Language adaptation & Hallucinations
    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=140)
    w = 0.25
    terms = [by_cat[c]["french_terms_preservation_rate_percentage"] or 0.0 for c in cats]
    lang_adapt = [((by_cat[c]["language_adaptation_average_score_20"] or 0.0) / 20.0) * 100.0 for c in cats]
    halluc = [by_cat[c]["hallucination_rate_percentage"] or 0.0 for c in cats]

    b1 = ax.bar([i - w for i in x], terms, width=w, color="#7c3aed", label="Préservation termes tech. FR (%)")
    b2 = ax.bar(x, lang_adapt, width=w, color="#0d9488", label="Adaptation linguistique (/20 -> %)")
    b3 = ax.bar([i + w for i in x], halluc, width=w, color="#ea580c", label="Taux d'hallucination (%)")
    for bars in (b1, b2, b3):
        _annotate_bars(ax, bars, "{:.1f}%")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 132)
    ax.set_ylabel("Pourcentage (%)")
    ax.set_title("SA-34 : Termes techniques français, adaptation de langue et hallucinations")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(loc="upper center", ncol=2, fontsize=8.5, frameon=True)
    fig.tight_layout()
    p2 = out_dir / "2_terms_adaptation_and_hallucination.png"
    fig.savefig(p2)
    plt.close(fig)
    charts.append(p2.name)

    # 3. Mean, Median P50 & P95 Latency by Category
    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=140)
    w = 0.25
    mean_l = [by_cat[c]["average_latency_seconds"] or 0.0 for c in cats]
    p50_l = [by_cat[c]["median_latency_seconds"] or 0.0 for c in cats]
    p95_l = [by_cat[c]["p95_latency_seconds"] or 0.0 for c in cats]

    b1 = ax.bar([i - w for i in x], mean_l, width=w, color="#2563eb", label="Latence moyenne (s)")
    b2 = ax.bar(x, p50_l, width=w, color="#0284c7", label="Médiane P50 (s)")
    b3 = ax.bar([i + w for i in x], p95_l, width=w, color="#1e293b", label="Latence P95 (s)")
    for bars in (b1, b2, b3):
        _annotate_bars(ax, bars, "{:.2f}s")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, max(p95_l + [10.0]) * 1.18)
    ax.set_ylabel("Secondes (s)")
    ax.set_title("SA-34 (Gemma 2 9B local) : Latence moyenne, médiane P50 et P95 par catégorie")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(loc="upper right", fontsize=8.5)
    fig.tight_layout()
    p3 = out_dir / "3_latency_by_category.png"
    fig.savefig(p3)
    plt.close(fig)
    charts.append(p3.name)

    # 4. 4-State Fallback Distribution & Trigger Appropriateness
    fig, ax = plt.subplots(figsize=(10, 5.4), dpi=140)
    rows = data["single_turn_results"]
    states = ["understood", "clarify", "abstain_unavailable", "fallback_reformulate"]
    state_colors = {
        "understood": "#16a34a",
        "clarify": "#f59e0b",
        "abstain_unavailable": "#0284c7",
        "fallback_reformulate": "#dc2626",
    }
    state_labels = {
        "understood": "understood",
        "clarify": "clarify",
        "abstain_unavailable": "abstain_unavailable",
        "fallback_reformulate": "fallback_reformulate",
    }
    w = 0.19
    offsets = [-1.5 * w, -0.5 * w, 0.5 * w, 1.5 * w]
    for off, st in zip(offsets, states):
        counts = [
            sum(1 for r in rows if r["language_category"] == c and r["predicted_fallback_state"] == st)
            for c in cats
        ]
        bars = ax.bar([i + off for i in x], counts, width=w, color=state_colors[st], label=state_labels[st])
        for b in bars:
            v = int(b.get_height())
            ax.text(b.get_x() + b.get_width() / 2.0, v + 0.15, str(v), ha="center", va="bottom", fontsize=8.5)

    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 10.5)
    ax.set_ylabel("Nombre de questions (/12)")
    ax.set_title("SA-34 : Distribution des 4 états de routage / fallback par catégorie")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(loc="upper right", fontsize=8.5)
    fig.tight_layout()
    p4 = out_dir / "4_fallback_states_by_category.png"
    fig.savefig(p4)
    plt.close(fig)
    charts.append(p4.name)

    return charts


def main() -> int:
    path = DEFAULT_SA34_OUTPUT_PATH
    if not path.exists():
        print(f"Fichier introuvable: {path}")
        return 1
    data = json.loads(path.read_text(encoding="utf-8"))
    data = refresh_sa34_summaries(data)
    charts = generate_sa34_charts(data)
    data["generated_charts"] = [f"results/sa34/{c}" for c in charts]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Graphiques SA-34 générés:", charts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
