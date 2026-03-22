"""
Application configuration.

Uses pydantic-settings to load values from environment variables (and an
optional .env file).  A single `Settings` instance is created at import time
and shared across the application via `get_settings()`.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Anthropic ---
    anthropic_api_key: str | None = Field(default=None, description="Anthropic API key. Required when LLM_PROVIDER=anthropic.")

    # --- Server ---
    host: str = Field("0.0.0.0", description="Bind host")
    port: int = Field(8000, description="Bind port")
    reload: bool = Field(False, description="Enable uvicorn auto-reload")
    log_level: str = Field("info", description="Log level")

    # --- CORS ---
    allowed_origins: list[str] = Field(
        default=["http://localhost:5173", "http://localhost:4173"],
        description="Allowed CORS origins",
    )

    # --- Graph store ---
    graph_store_path: Path = Field(
        Path("./data/graph.ttl"),
        description="File path for persisted RDF graph (Turtle format)",
    )

    # --- Extraction pipeline ---
    chunk_size: int = Field(4000, description="Characters per extraction chunk")
    chunk_overlap: int = Field(200, description="Character overlap between chunks")
    extraction_model: str = Field(
        "claude-sonnet-4-20250514",
        description="Claude model ID used for entity/relation extraction",
    )

    # --- LLM provider selection ---
    # One-line change: set LLM_PROVIDER=gemini (or LLM_PROVIDER=anthropic).
    # The factory in app.extraction.llm_client reads this and returns the
    # appropriate client; all extraction code is provider-agnostic.
    llm_provider: str = Field(
        "anthropic",
        description=(
            "Active LLM provider. Supported values: 'anthropic', 'gemini'. "
            "Change with LLM_PROVIDER env var — no code changes required."
        ),
    )

    # --- Google / Gemini ---
    google_api_key: str | None = Field(
        default=None,
        description="Google API key for Gemini. Required when LLM_PROVIDER=gemini.",
    )
    gemini_model: str = Field(
        "gemini-3-flash-preview",
        description="Gemini model ID. Used when LLM_PROVIDER=gemini.",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached application settings singleton."""
    return Settings()  # type: ignore[call-arg]
