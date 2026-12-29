"""Application configuration for TracePilot AI."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = Field(default="127.0.0.1", alias="TRACEPILOT_HOST")
    port: int = Field(default=8000, alias="TRACEPILOT_PORT")
    db_path: str = Field(default="data/tracepilot.db", alias="TRACEPILOT_DB_PATH")
    cors_origins: str = Field(
        default="http://127.0.0.1:5173,http://localhost:5173",
        alias="TRACEPILOT_CORS_ORIGINS",
    )

    # Privacy & Consent
    external_ai_consent: bool = Field(default=False, alias="TRACEPILOT_EXTERNAL_AI_CONSENT")
    external_langfuse_consent: bool = Field(
        default=False, alias="TRACEPILOT_EXTERNAL_LANGFUSE_CONSENT"
    )
    metadata_only_tracing: bool = Field(default=True, alias="TRACEPILOT_METADATA_ONLY_TRACING")
    max_payload_chars: int = Field(default=8000, alias="TRACEPILOT_MAX_PAYLOAD_CHARS")

    # AI Providers
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1", alias="GROQ_BASE_URL")
    groq_model: str = Field(default="openai/gpt-oss-20b", alias="GROQ_MODEL")

    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_base_url: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta",
        alias="GEMINI_BASE_URL",
    )
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")

    # Langfuse SDK
    langfuse_public_key: str = Field(default="", alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str = Field(default="", alias="LANGFUSE_SECRET_KEY")
    langfuse_base_url: str = Field(default="http://127.0.0.1:3000", alias="LANGFUSE_BASE_URL")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_db_path(self) -> Path:
        path = Path(self.db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def is_langfuse_external(self) -> bool:
        """Return True if LANGFUSE_BASE_URL points to a non-localhost host."""
        parsed = urlparse(self.langfuse_base_url)
        host = (parsed.hostname or "").lower()
        return host not in {"127.0.0.1", "localhost", "::1", ""}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
