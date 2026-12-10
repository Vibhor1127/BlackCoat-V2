"""Environment-backed application configuration."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated settings. Secrets never receive unsafe defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="BLACKCOAT_",
        case_sensitive=False,
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "BlackCoat V2"
    api_prefix: str = "/api/v1"
    allowed_origins: list[str] = ["http://localhost:5173"]
    database_url: str = "sqlite:///./blackcoat-dev.db"
    session_ttl_minutes: int = 480
    session_idle_minutes: int = 60
    login_failure_limit: int = 5
    login_lock_minutes: int = 15
    nim_api_key: SecretStr | None = None
    nim_base_url: str = "https://integrate.api.nvidia.com/v1"
    nim_model: str | None = None
    nim_timeout_seconds: float = 30.0

    @property
    def ai_enabled(self) -> bool:
        return self.nim_api_key is not None and self.nim_model is not None

    @property
    def session_cookie_name(self) -> str:
        if self.environment == "production":
            return "__Host-blackcoat_session"
        return "blackcoat_session"

    @property
    def csrf_cookie_name(self) -> str:
        if self.environment == "production":
            return "__Host-blackcoat_csrf"
        return "blackcoat_csrf"


@lru_cache
def get_settings() -> Settings:
    return Settings()
