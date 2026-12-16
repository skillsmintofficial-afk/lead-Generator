from functools import lru_cache
from pathlib import Path
from secrets import token_urlsafe
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8-sig", extra="ignore")

    app_env: Literal["development", "production", "test"] = "development"
    app_origin: str = "http://localhost:5173"
    database_url: str = "postgresql+psycopg://signalwork:local-development-only@127.0.0.1:5432/signalwork"
    jwt_secret: SecretStr = SecretStr("")
    admin_email: str = ""
    admin_password_hash: SecretStr = SecretStr("")
    admin_name: str = "Signalwork Admin"
    leadboxer_api_key: SecretStr = SecretStr("")
    leadboxer_domain_enrichment: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    smtp_starttls: bool = True

    @model_validator(mode="after")
    def validate_environment(self):
        secret = self.jwt_secret.get_secret_value()
        self.app_origin = self.app_origin.rstrip("/")
        self.admin_email = self.admin_email.strip().lower()
        if self.app_env == "production":
            if len(secret) < 32 or not self.app_origin.startswith("https://"):
                raise ValueError("Production requires a JWT secret of at least 32 characters and an HTTPS app origin.")
            if not self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
                raise ValueError("Production requires PostgreSQL.")
            if not self.admin_email or not self.admin_password_hash.get_secret_value().strip():
                raise ValueError("Production requires ADMIN_EMAIL and ADMIN_PASSWORD_HASH.")
            if self.smtp_host and not self.smtp_starttls:
                raise ValueError("Production SMTP requires STARTTLS.")
        if not secret:
            self.jwt_secret = SecretStr(token_urlsafe(48))
        return self

    @property
    def allowed_origins(self) -> tuple[str, ...]:
        """Exact-match origin allowlist. APP_ORIGIN may list several, comma-separated."""
        return tuple(item.strip().rstrip("/") for item in self.app_origin.split(",") if item.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
