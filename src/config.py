"""Configuration loading for the AutoApply Engine."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.models import UserProfile


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    GROQ_API_KEY: str
    DISCORD_WEBHOOK_URL: str
    GOOGLE_SHEETS_ID: str
    LINKEDIN_EMAIL: str
    LINKEDIN_PASSWORD: str
    SAFE_MODE: bool = True
    MAX_APPLICATIONS_PER_DAY: int = Field(default=30, ge=1, le=30)
    MIN_MATCH_SCORE: int = Field(default=80, ge=0, le=100)
    APPLY_DELAY_MIN_SECONDS: float = Field(default=3.0, gt=0)
    APPLY_DELAY_MAX_SECONDS: float = Field(default=8.0, gt=0)
    PROFILE_PATH: Path = Path("data/profile.json")
    RESUME_PATH: Path = Path("data/resume.pdf")
    DB_PATH: Path = Path("data/applied_jobs.db")
    LOG_PATH: Path = Path("logs/autoapply.log")
    GMAIL_OAUTH_CREDENTIALS_PATH: Path = Path("credentials/google_credentials.json")
    GMAIL_TOKEN_PATH: Path = Path("credentials/gmail_oauth_token.json")

    @model_validator(mode="after")
    def validate_delays(self) -> "Settings":
        """Ensure application delay bounds are valid."""
        if self.APPLY_DELAY_MIN_SECONDS >= self.APPLY_DELAY_MAX_SECONDS:
            raise ValueError("APPLY_DELAY_MIN_SECONDS must be less than APPLY_DELAY_MAX_SECONDS")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def load_profile() -> UserProfile:
    """Load and validate the user profile JSON file."""
    settings = get_settings()
    profile_path = settings.PROFILE_PATH
    with profile_path.open("r", encoding="utf-8") as file:
        profile_data: object = json.load(file)
    profile = UserProfile.model_validate(profile_data)
    if profile.resume_path != settings.RESUME_PATH:
        profile = profile.model_copy(update={"resume_path": settings.RESUME_PATH})
        UserProfile.model_validate(profile.model_dump())
    return profile


__all__ = ["Settings", "get_settings", "load_profile"]
