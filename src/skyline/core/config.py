"""Typed environment-backed application settings."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    public_host: str = "localhost:8000"
    database_url: str = "postgresql+asyncpg://skyline:skyline@localhost:5432/skyline"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    provider_mode: Literal["mock", "live"] = "mock"
    storage_mode: Literal["memory", "postgres"] = "memory"
    search_mode: Literal["memory", "qdrant"] = "memory"
    session_mode: Literal["memory", "redis"] = "memory"
    api_url: str = "http://127.0.0.1:8000"
    data_dir: str = "data"
    twilio_account_sid: str = ""
    twilio_auth_token: SecretStr = SecretStr("")
    twilio_phone_number: str = ""
    human_agent_phone: str = ""
    deepgram_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    elevenlabs_api_key: SecretStr = SecretStr("")
    cohere_api_key: SecretStr = SecretStr("")
    embedding_model: str = "text-embedding-3-small"
    chat_model: str = "gpt-4o-mini"
    tts_model: str = "gpt-4o-mini-tts"


@lru_cache
def get_settings() -> Settings:
    """Return the cached process settings instance."""
    return Settings()
