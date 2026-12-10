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
    nim_api_key: SecretStr | None = None
    nim_base_url: str = "https://integrate.api.nvidia.com/v1"
    nim_model: str | None = None

    @property
    def ai_enabled(self) -> bool:
        return self.nim_api_key is not None and self.nim_model is not None


@lru_cache
def get_settings() -> Settings:
    return Settings()
