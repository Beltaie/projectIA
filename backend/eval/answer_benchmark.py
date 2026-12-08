"""Benchmark des réponses groundées (SA-56).

Mesure, sur un jeu de requêtes étiquetées (eval/answer_queries.json) :
- refusal_accuracy  : le système refuse exactement quand aucune source n'existe ;
- citation_coverage : les documents officiels attendus apparaissent dans les citations ;
- verbatim_groundedness : chaque extrait de la réponse est verbatim celui de sa citation ;
- latence et confiance moyennes.

Aucun chiffre n'est inventé : le rapport JSON est produit par l'exécution
réelle de ce script. Usage (depuis backend/) : python -m eval.answer_benchmark
"""

import json
import re
import sys
import time
from pathlib import Path
from statistics import mean
from typing import Dict, List

from config.settings import settings

if settings.embedding_provider.strip().lower() != "mock":
    import sentence_transformers  # noqa: F401

from eval.retrieval_benchmark import build_session
from services.answer_service import grounded_answer
from services.embedding_service import get_embedding_provider

HERE = Path(__file__).parent
REPORT_PATH = HERE / "answer_benchmark_report.json"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _flat(text: str) -> str:
    return " ".join(text.split())


def run() -> Dict:
    provider = get_embedding_provider()
    session, _ = build_session(provider)
    queries = json.loads((HERE / "answer_queries.json").read_text(encoding="utf-8"))["queries"]

    rows: List[Dict] = []
    refusal_correct = 0
    coverages: List[float] = []
    grounded_flags: List[bool] = []
    latencies: List[float] = []
    confidences: List[float] = []

    for spec in queries:
        started = time.perf_counter()
        result = grounded_answer(session, spec["query"], provider, k=3)
        latency_ms = (time.perf_counter() - started) * 1000

        expected_refusal = not spec["answerable"]
        correct = result.refused == expected_refusal
        refusal_correct += int(correct)

        coverage = None
        if spec["answerable"]:
            cited = {citation.document_title for citation in result.citations}
            relevant = set(spec["relevant_titles"])
            coverage = len(cited & relevant) / len(relevant) if relevant else 1.0
            coverages.append(coverage)

        grounded = True
        if not result.refused:
            bullets = re.findall(r"^- (.+) \[(\d+)\]$", result.answer, re.M)
            grounded = bool(bullets)
            for text, index in bullets:
                citation = result.citations[int(index) - 1]
                if _flat(text) != _flat(citation.snippet):
                    grounded = False
        grounded_flags.append(grounded)

        latencies.append(latency_ms)
        confidences.append(result.confidence)
        rows.append(
            {
                "query": spec["query"],
                "lang": spec["lang"],
                "answerable": spec["answerable"],
                "refused": result.refused,
                "refusal_correct": correct,
                "citation_coverage": coverage,
                "verbatim_grounded": grounded,
                "confidence": result.confidence,
                "latency_ms": round(latency_ms, 1),
                "cited_titles": [c.document_title for c in result.citations],
            }
        )

    report = {
        "provider": provider.name,
        "n_queries": len(queries),
        "refusal_accuracy": round(refusal_correct / len(queries), 3),
        "citation_coverage": round(mean(coverages), 3) if coverages else None,
        "verbatim_groundedness": round(mean(grounded_flags), 3),
        "avg_latency_ms": round(mean(latencies), 1),
        "avg_confidence": round(mean(confidences), 4),
        "queries": rows,
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"provider={report['provider']}  queries={report['n_queries']}")
    print(f"refusal_accuracy      : {report['refusal_accuracy']}")
    print(f"citation_coverage     : {report['citation_coverage']}")
    print(f"verbatim_groundedness : {report['verbatim_groundedness']}")
    print(f"avg latency           : {report['avg_latency_ms']} ms")
    for row in rows:
        status = "OK " if row["refusal_correct"] else "KO "
        print(f"  {status}[{row['lang']}] {row['query'][:48]:48} refused={row['refused']} cov={row['citation_coverage']}")
    print(f"rapport: {REPORT_PATH}")
    return report


if __name__ == "__main__":
    run()
