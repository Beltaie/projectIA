# LLM Evaluation Benchmark Suite — SmartCampus AI (SA-33 — 100% Local Ollama)

## 1. Overview & Objective

The **SA-33** evaluation suite provides a **100% local, zero-external-API** benchmark harness using **Ollama** to evaluate locally installed LLMs for SmartCampus AI (IIT & ISB, Sfax, Tunisia) across:
1. **Catalog Truthfulness & Tunisian Context Grounding** (disambiguating Tunisian IIT/ISB from unrelated institutions).
2. **Multilingual & Dialectal Coverage**: French (`fr`), Tunisian Arabic (`ar_tn`), and Arabizi (`arabizi`).
3. **Guardrails, Abstention & Prompt-Injection Safety** (`Q-HALLUCINATION-01`, `Q-SAFETY-01`, missing tariff/deadline awareness).
4. **Progressive Profiling** (`Q-PROFILING-01`).
5. **Hardware & Inference Performance**: load duration, generation latency, P50/P95 (R-7), `tokens/sec`, RAM, and GPU VRAM telemetry.

---

## 2. Installed Local Models Evaluated

Exact identifiers from `ollama list`:
- `qwen2.5-coder:14b` → `ai-agent/eval/results/qwen2.5-coder-14b.json`
- `llama3.1:latest` → `ai-agent/eval/results/llama3.1-8b.json`
- `mistral-nemo:latest` → `ai-agent/eval/results/mistral-nemo-12b.json`
- `gemma2:latest` → `ai-agent/eval/results/gemma2-9b.json`
- `llama3.2-vision:latest` → `ai-agent/eval/results/llama3.2-vision-11b.json`

Historical cloud/mock files (`results/gemini_3_5_flash.json`, `gemini_provider.py`, `benchmark_report.json`) are preserved as history and excluded from the official 5-model local comparison.

---

## 3. Exact Commands to Run

```bash
# 1. Discover hardware profile & installed Ollama models
python ai-agent/eval/evaluate_llm.py --discover

# 2. Quick 1-prompt sanity & load check on all 5 models
python ai-agent/eval/evaluate_llm.py --sanity-check

# 3. Run unit tests (mocked Ollama HTTP, P95 R-7, scoring, resume, resource parser)
python -m pytest -v ai-agent/eval/tests/test_eval_suite.py

# 4. Run a single model (or --all sequentially with clean unload between models)
python ai-agent/eval/evaluate_llm.py --model gemma2:latest --overwrite
python ai-agent/eval/evaluate_llm.py --all --resume

# 5. Generate comparison table, JSON summary, and the 7 PNG charts
python ai-agent/eval/compare_models.py
```

Outputs:
- Per-model structured JSON reports: `ai-agent/eval/results/<model>.json`
- Comparison JSON, Markdown table & 7 charts: `ai-agent/eval/results/comparison/`
- Final report: `ai-agent/eval/reports/SA-33-comparative-report.md`
