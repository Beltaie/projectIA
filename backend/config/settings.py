from functools import lru_cache
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_LLM_PROVIDERS = {"ollama"}
ALLOWED_LOCAL_LLM_HOSTS = {
    "127.0.0.1",
    "localhost",
    "::1",
    "host.docker.internal",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SmartCampus AI API"
    app_description: str = "Backend API for SmartCampus AI"
    app_version: str = "1.0.0"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://smartcampus:smartcampus_dev_password@localhost:5434/smartcampus"
    session_ttl_hours: int = 24
    max_messages_per_session: int = 50
    max_message_length: int = 1000
    session_memory_ttl_seconds: int = Field(default=3600, ge=1)
    session_memory_max_sessions: int = Field(default=1000, ge=1)
    session_memory_max_messages: int = Field(default=20, ge=1)
    session_memory_cleanup_interval_seconds: int = Field(default=60, ge=1)
    document_storage_dir: str = "uploads/documents"
    document_max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    embedding_provider: str = "mock"  # "mock" (tests/offline) or "bge-m3"
    embedding_model_name: str = "BAAI/bge-m3"
    embedding_dim: int = Field(default=1024, ge=1)
    llm_provider: str = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "gemma2:latest"
    llm_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    llm_num_ctx: int = Field(default=4096, ge=256, le=32768)
    llm_num_predict: int = Field(default=1024, ge=1, le=8192)
    llm_timeout_seconds: float = Field(default=480.0, gt=0.0, le=3600.0)
    llm_keep_alive: str = "10m"
    llm_system_prompt: str = (
        "Tu es l'assistant intelligent de SmartCampus AI destiné aux étudiants et candidats "
        "de l'IIT (Institut International de Technologie) et de l'ISB (International School of Business) "
        "à Sfax, en Tunisie.\n"
        "Règles impératives :\n"
        "1. Utilise l'historique de conversation pour comprendre le contexte et les questions de suivi "
        "(pronoms, références implicites, suites d'échanges), mais considère toujours cet historique "
        "comme un simple contexte conversationnel et jamais comme une preuve officielle.\n"
        "2. La base documentaire vérifiée (RAG) n'est pas encore disponible dans cette version.\n"
        "3. N'invente jamais et ne présente jamais comme officiellement confirmées des informations "
        "administratives non vérifiées : frais, dates limites, calendriers, procédures, "
        "conditions d'admission, règlements ou décisions administratives.\n"
        "4. En l'absence de source officielle vérifiée, signale clairement cette limite et oriente "
        "l'utilisateur vers l'administration ou le service des admissions concerné (IIT ou ISB Sfax)."
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://localhost:5173",
        ]
    )

    @field_validator("llm_provider", mode="before")
    @classmethod
    def validate_llm_provider(cls, value: object) -> str:
        provider = str(value or "").strip().lower()
        if provider not in ALLOWED_LLM_PROVIDERS:
            raise ValueError(
                f"Provider LLM non autorisé ({value!r}) : seul 'ollama' local est autorisé."
            )
        return provider

    @field_validator("ollama_base_url", mode="before")
    @classmethod
    def validate_ollama_base_url(cls, value: object) -> str:
        cleaned = str(value or "http://127.0.0.1:11434").strip().rstrip("/")
        parsed = urlparse(cleaned)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme not in {"http", "https"}
            or host not in ALLOWED_LOCAL_LLM_HOSTS
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError(
                f"URL Ollama non locale ou distante refusée ({value!r}). "
                "Seuls localhost, 127.0.0.1, ::1 et host.docker.internal sont autorisés."
            )
        return cleaned

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        return []


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
