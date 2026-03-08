"""
Application configuration module.

Loads environment variables from a .env file using pydantic-settings.
Provides a singleton Settings instance for use across the application.
"""

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Resolve .env path relative to this file (project root is 2 levels up from core/)
_ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"
    ALLOWED_ORIGINS: list[str] = [
        "http://localhost:8000", "http://127.0.0.1:8000",
        "http://localhost:8002", "http://127.0.0.1:8002",
        "http://localhost:5500", "http://127.0.0.1:5500",
        "http://localhost:5501", "http://127.0.0.1:5501",
        "http://localhost:3000", "http://127.0.0.1:3000",
    ]
    COOKIES_FILE: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_KEY: str = ""

    # Stage 2 — AI API Keys
    GROQ_API_KEY: str | None = None
    OPENAI_API_KEY: str | None = None

    # Stage 2 — Feature flags
    ENABLE_TRANSCRIPTION: bool = True
    ENABLE_VISION: bool = True
    MAX_FRAME_COUNT: int = 4
    TEMP_DIR: str = "../temp"

    # Stage 3 — Google Places
    GOOGLE_PLACES_API_KEY: str | None = None
    ENABLE_GEOCODING: bool = True
    MAX_LOCATIONS_TO_VALIDATE: int = 5

    # Stage 4 — Planning Agent
    ENABLE_PLANNING: bool = True
    DEFAULT_TRIP_DAYS: int = 2

    # Stage 4 — Live pricing search
    TAVILY_API_KEY: str | None = None

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_allowed_origins(cls, v: str | list[str]) -> list[str]:
        """Split comma-separated origins string into a list."""
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    @property
    def cookies_file_path(self) -> Path | None:
        """Resolve the cookie file path. Returns None if not configured or file doesn't exist."""
        if not self.COOKIES_FILE:
            return None
        project_root = Path(__file__).resolve().parent.parent.parent
        cookie_path = project_root / self.COOKIES_FILE
        if cookie_path.is_file():
            return cookie_path
        return None

    @property
    def supabase_configured(self) -> bool:
        """Check if Supabase credentials are properly configured (not placeholder values)."""
        if not self.SUPABASE_URL or not self.SUPABASE_KEY:
            return False
        if "your-project" in self.SUPABASE_URL or "your-anon-key" in self.SUPABASE_KEY:
            return False
        return True

    @property
    def groq_available(self) -> bool:
        """Check if Groq API key is configured."""
        return bool(self.GROQ_API_KEY)

    @property
    def openai_available(self) -> bool:
        """Check if OpenAI API key is configured."""
        return bool(self.OPENAI_API_KEY)

    @property
    def any_llm_available(self) -> bool:
        """Check if any LLM API key is available."""
        return self.groq_available or self.openai_available

    @property
    def tavily_available(self) -> bool:
        """Check if Tavily API key is configured for live price search."""
        return bool(self.TAVILY_API_KEY)

    @property
    def google_places_available(self) -> bool:
        """Check if Google Places API key is configured."""
        return bool(self.GOOGLE_PLACES_API_KEY)

    @property
    def temp_dir_path(self) -> Path:
        """Resolve the temp directory path relative to project root."""
        project_root = Path(__file__).resolve().parent.parent.parent
        return project_root / "temp"


settings = Settings()
