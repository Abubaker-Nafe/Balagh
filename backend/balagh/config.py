# Typed environment settings define database connections, secrets, provider models, optional features and safety limits.
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_PILOT_IMAGE_BYTES = 5 * 1024 * 1024
RateUSD = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=6)]


class GroqModelRates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_per_million: RateUSD | None = None
    output_per_million: RateUSD | None = None
    audio_per_hour: RateUSD | None = None


# Read configuration from environment variables and the ignored local .env file, validating types and ranges.
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    database_url: str
    database_schema: Literal["balagh"] | None = None
    staff_session_secret: SecretStr = SecretStr("")
    staff_secure_cookie: bool = True
    demo_reviewer_username: str = ""
    demo_reviewer_password: SecretStr = SecretStr("")
    pilot_admin_username: str = ""
    pilot_admin_password: SecretStr = SecretStr("")
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_webhook_secret: SecretStr = SecretStr("")
    telegram_test_chat_ids: str = ""
    telegram_public_access_enabled: bool = False
    draft_idle_minutes: int = Field(default=30, ge=1, le=1440)
    pilot_workflow_enabled: bool = False
    pilot_image_max_bytes: int = Field(default=DEFAULT_PILOT_IMAGE_BYTES, ge=1, le=10 * 1024 * 1024)
    information_wait_hours: int = Field(default=168, ge=1, le=8760)
    app_base_url: str = ""
    website_auth_token_ttl_seconds: int = Field(default=180, ge=120, le=300)
    groq_api_key: SecretStr = SecretStr("")
    groq_asr_model: str = "whisper-large-v3"
    groq_vision_model: str = "qwen/qwen3.8-27b"
    groq_triage_model: str = "qwen/qwen3.8-27b"
    groq_usage_enabled: bool = False
    groq_daily_request_limit: int | None = Field(default=None, ge=0)
    groq_monthly_request_limit: int | None = Field(default=None, ge=0)
    groq_model_rates_usd: dict[str, GroqModelRates] = Field(default_factory=dict)
    duplicate_embeddings_enabled: bool = False
    report_embedding_cache_enabled: bool = False
    municipal_ai_settings_enabled: bool = False
    knowledge_base_enabled: bool = False
    staff_agent_jobs_enabled: bool = False
    worker_health_enabled: bool = False
    jenin_rag_enabled: bool = False
    jenin_municipality_id: str = Field(default="jenin", min_length=1, max_length=32, pattern=r"^[a-z][a-z0-9_-]*$")
    jenin_corpus_root: Path = Path("knowledge_base/jenin")
    jenin_model_cache: Path = Path("/opt/balagh/e5")
    jenin_model_allow_download: bool = False
    jenin_sync_admin_username: str = ""
    map_tile_url: str = ""
    map_tile_attribution: str = ""
    analytics_database_url: SecretStr = SecretStr("")
    pilot_duplicate_lookback_days: int = Field(default=90, ge=1, le=365)
    pilot_duplicate_radius_meters: int = Field(default=150, ge=1, le=5000)

    # Require the usage ledger when request caps or pricing settings are provided.
    @model_validator(mode="after")
    def require_groq_usage_tracking(self):
        if not self.groq_usage_enabled and (
            self.groq_daily_request_limit is not None
            or self.groq_monthly_request_limit is not None
            or self.groq_model_rates_usd
        ):
            raise ValueError("Set GROQ_USAGE_ENABLED=true to configure Groq limits or rates.")
        return self

    def test_chat_ids(self) -> frozenset[int]:
        return frozenset(
            int(chat_id)
            for chat_id in self.telegram_test_chat_ids.split(",")
            if chat_id.strip()
        )
