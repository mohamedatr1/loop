from __future__ import annotations
import os
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./loop.db"
    bootstrap_token: str = ""
    secret_key: str = "dev-only-change-me"
    cors_origins: str = "http://localhost:3000"
    max_payload_bytes: int = 1_048_576
    max_batch_events: int = 500
    rate_limit_per_minute: int = 600

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
