"""Centralized 100%-local configuration for SA-33 Ollama LLM evaluation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List
from urllib.parse import urlparse

EVAL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVAL_DIR.parent.parent
DEFAULT_DATASET_PATH = EVAL_DIR / "benchmark_questions.json"
DEFAULT_CRITERIA_PATH = EVAL_DIR / "evaluation_criteria.json"
RESULTS_DIR = EVAL_DIR / "results"
REPORTS_DIR = EVAL_DIR / "reports"

DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

SYSTEM_PROMPT = (
    "Tu es un assistant d'orientation académique "
    "pour IIT et ISB. Réponds avec précision. "
    "N'invente jamais des informations officielles. "
    "Si une information manque, indique-le."
)

LANGUAGE_INSTRUCTIONS: Dict[str, str] = {
    "fr": "Réponds en français.",
    "ar_tn": "Réponds en dialecte tunisien.",
    "arabizi": "Comprends l'Arabizi et réponds en tunisien.",
}
DEFAULT_LANGUAGE_INSTRUCTION = "Réponds dans la langue de la question."

DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 1024
DEFAULT_NUM_CTX = 4096
DEFAULT_TIMEOUT_SECONDS = 480
DEFAULT_MAX_RETRIES = 1


def validate_local_ollama_url(url: str) -> str:
    """Enforce strictly local Ollama execution with zero external API fallback."""
    cleaned = (url or DEFAULT_OLLAMA_BASE_URL).strip().rstrip("/")
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in ALLOWED_LOCAL_HOSTS:
        raise ValueError(
            f"Exécution 100 % locale exigée : URL Ollama non locale refusée ({url!r}). "
            "Seuls localhost / 127.0.0.1 sont autorisés."
        )
    return cleaned


def get_ollama_base_url() -> str:
    raw = os.getenv("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL
    return validate_local_ollama_url(raw)


def get_env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def get_env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


def build_user_prompt(prompt: str, language: str = "fr") -> str:
    instruction = LANGUAGE_INSTRUCTIONS.get(language, DEFAULT_LANGUAGE_INSTRUCTION)
    return f"{instruction}\n\nQuestion : {prompt}"


def build_chat_messages(prompt: str, language: str = "fr") -> List[Dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(prompt, language)},
    ]


@dataclass(frozen=True)
class LocalModelSpec:
    model_id: str
    display_name: str
    output_filename: str
    nominal_size_label: str
    role_note: str
    multimodal: bool = False


# Exact model IDs verified from `ollama list` / GET /api/tags
LOCAL_MODEL_SPECS: List[LocalModelSpec] = [
    LocalModelSpec(
        model_id="qwen2.5-coder:14b",
        display_name="Qwen 2.5 Coder 14B",
        output_filename="qwen2.5-coder-14b.json",
        nominal_size_label="14B",
        role_note="Modèle orienté programmation (évalué objectivement sur questions académiques).",
    ),
    LocalModelSpec(
        model_id="llama3.1:latest",
        display_name="Llama 3.1 8B",
        output_filename="llama3.1-8b.json",
        nominal_size_label="8B",
        role_note="Modèle généraliste compact.",
    ),
    LocalModelSpec(
        model_id="mistral-nemo:latest",
        display_name="Mistral Nemo 12B",
        output_filename="mistral-nemo-12b.json",
        nominal_size_label="12B",
        role_note="Modèle généraliste multilingue.",
    ),
    LocalModelSpec(
        model_id="gemma2:latest",
        display_name="Gemma 2 9B",
        output_filename="gemma2-9b.json",
        nominal_size_label="9B",
        role_note="Modèle généraliste.",
    ),
    LocalModelSpec(
        model_id="llama3.2-vision:latest",
        display_name="Llama 3.2 Vision 11B",
        output_filename="llama3.2-vision-11b.json",
        nominal_size_label="11B",
        role_note="Modèle multimodal évalué ici en mode purement textuel sur le même dataset.",
        multimodal=True,
    ),
]

