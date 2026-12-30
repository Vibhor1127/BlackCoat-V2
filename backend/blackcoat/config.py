"""Environment-backed application configuration."""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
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
    privacy_mapping_key: SecretStr | None = None
    nim_base_url: str = "https://integrate.api.nvidia.com/v1"
    nim_model: str | None = None
    nim_model_revision: str = ""
    nim_trial_mode: bool = True
    nim_timeout_seconds: float = 30.0
    nim_max_retries: int = Field(default=2, ge=0, le=5)
    nim_retry_backoff_seconds: float = Field(default=0.5, ge=0, le=10)
    nim_max_prompt_chars: int = Field(default=60_000, ge=1)
    nim_input_token_budget: int = Field(default=16_000, ge=1)
    # Hybrid drafting needs room for a complete structured submission. Existing
    # tests that need a small cap set this explicitly.
    nim_max_output_tokens: int = Field(default=4096, ge=1)
    nim_request_cost_budget_usd: Decimal = Field(default=Decimal("0.25"), ge=0)
    nim_input_cost_per_1k_usd: Decimal = Field(default=Decimal("0"), ge=0)
    nim_output_cost_per_1k_usd: Decimal = Field(default=Decimal("0"), ge=0)

    # Document storage. The local backend is for development and single-node use.
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_root: str = "./var/storage"
    max_upload_bytes: int = 25_000_000
    max_pdf_pages: int = 400
    max_extract_chars_per_page: int = 40_000
    upload_rate_limit_per_hour: int = 30

    # Malware scanning must be configured before a file leaves quarantine.
    malware_scan_backend: Literal["clamav", "unavailable"] = "unavailable"
    clamav_host: str = "127.0.0.1"
    clamav_port: int = 3310
    clamav_timeout_seconds: float = 10.0
    processing_lease_seconds: int = 300
    max_pending_jobs: int = 1000

    # Bounded page-level OCR. OCR text is always marked unverified.
    ocr_enabled: bool = True
    ocr_command: str = "tesseract"
    ocr_languages: str = "eng+hin"
    ocr_timeout_seconds: float = 30.0
    ocr_min_chars: int = 80
    ocr_max_pages_per_job: int = 20
    ocr_image_dpi: int = 200
    ocr_confidence_threshold: float = 60.0

    # Cache and rate-limit layer. PostgreSQL stays authoritative; Redis is optional.
    redis_mode: Literal["disabled", "standalone", "cluster", "sentinel"] = "disabled"
    redis_url: str = "redis://127.0.0.1:6379/0"
    redis_sentinel_master: str = "blackcoat"
    redis_timeout_seconds: float = 1.0

    @model_validator(mode="after")
    def require_scanner_in_production(self) -> "Settings":
        if self.environment == "production" and self.malware_scan_backend != "clamav":
            raise ValueError("Production requires the ClamAV malware scanner")
        return self

    @property
    def ai_enabled(self) -> bool:
        configured = bool((self.nim_model or "").strip())
        trial = self.nim_trial_mode and self.environment == "development"
        return self.nim_api_key is not None and (configured or trial)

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
