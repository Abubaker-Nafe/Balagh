from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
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
    draft_idle_minutes: int = Field(default=30, ge=1, le=1440)
    groq_api_key: SecretStr = SecretStr("")
    groq_asr_model: str = "whisper-large-v3"
    groq_vision_model: str = "qwen/qwen3.8-27b"
    groq_triage_model: str = "qwen/qwen3.8-27b"
    duplicate_embeddings_enabled: bool = False

    def test_chat_ids(self) -> frozenset[int]:
        return frozenset(
            int(chat_id)
            for chat_id in self.telegram_test_chat_ids.split(",")
            if chat_id.strip()
        )
