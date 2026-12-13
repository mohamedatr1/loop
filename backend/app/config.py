from __future__ import annotations
from functools import lru_cache
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _f(default, *names):
    return Field(default=default, validation_alias=AliasChoices(*names))


class Settings(BaseSettings):
    database_url: str = _f("sqlite:///./loop.db", "DATABASE_URL")
    bootstrap_token: str = _f("", "LOOP_BOOTSTRAP_TOKEN", "BOOTSTRAP_TOKEN")
    secret_key: str = _f("dev-only-change-me", "LOOP_SECRET_KEY", "SECRET_KEY")
    cors_origins: str = _f("http://localhost:3000", "LOOP_CORS_ORIGINS", "CORS_ORIGINS")
    max_payload_bytes: int = _f(1_048_576, "LOOP_MAX_PAYLOAD_BYTES", "MAX_PAYLOAD_BYTES")
    max_batch_events: int = _f(500, "LOOP_MAX_BATCH_EVENTS", "MAX_BATCH_EVENTS")
    rate_limit_per_minute: int = _f(600, "LOOP_RATE_LIMIT_PER_MINUTE", "RATE_LIMIT_PER_MINUTE")
    rate_limit_backend: str = _f("db", "LOOP_RATE_LIMIT_BACKEND", "RATE_LIMIT_BACKEND")  # db (shared) | memory
    storage_dir: str = _f("./loop-data", "LOOP_STORAGE_DIR", "STORAGE_DIR")
    offload_threshold_bytes: int = _f(65536, "LOOP_OFFLOAD_THRESHOLD_BYTES", "OFFLOAD_THRESHOLD_BYTES")  # 0 disables
    s3_bucket: str = _f("", "LOOP_S3_BUCKET", "S3_BUCKET")
    allow_registration: bool = _f(False, "LOOP_ALLOW_REGISTRATION", "ALLOW_REGISTRATION")
    oidc_issuer: str = _f("", "LOOP_OIDC_ISSUER", "OIDC_ISSUER")
    oidc_client_id: str = _f("", "LOOP_OIDC_CLIENT_ID", "OIDC_CLIENT_ID")
    oidc_client_secret: str = _f("", "LOOP_OIDC_CLIENT_SECRET", "OIDC_CLIENT_SECRET")
    oidc_redirect_uri: str = _f("", "LOOP_OIDC_REDIRECT_URI", "OIDC_REDIRECT_URI")
    smtp_host: str = _f("", "LOOP_SMTP_HOST", "SMTP_HOST")
    smtp_port: int = _f(587, "LOOP_SMTP_PORT", "SMTP_PORT")
    smtp_username: str = _f("", "LOOP_SMTP_USERNAME", "SMTP_USERNAME")
    smtp_password: str = _f("", "LOOP_SMTP_PASSWORD", "SMTP_PASSWORD")
    smtp_from: str = _f("loop@localhost", "LOOP_SMTP_FROM", "SMTP_FROM")
    expose_reset_token: bool = _f(False, "LOOP_EXPOSE_RESET_TOKEN", "EXPOSE_RESET_TOKEN")  # dev-only: return token in API response
    env: str = _f("development", "LOOP_ENV", "ENV")
    metrics_token: str = _f("", "LOOP_METRICS_TOKEN", "METRICS_TOKEN")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
