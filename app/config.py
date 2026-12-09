from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "JOSEPH"
    joseph_default_provider: Literal["local", "cloud"] = "local"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen2.5:14b"

    # Conversation storage and retention. Retention 0 keeps conversations until
    # they are deleted explicitly.
    joseph_database_path: Path = Path("data/joseph.db")
    joseph_retention_days: int = Field(default=30, ge=0, le=3650)
    joseph_history_limit: int = Field(default=20, ge=1, le=100)

    # Request controls. A rate limit of 0 disables it.
    joseph_rate_limit_per_minute: int = Field(default=60, ge=0, le=10000)
    joseph_max_concurrent_requests: int = Field(default=16, ge=1, le=1000)
    joseph_max_request_bytes: int = Field(default=65536, ge=1024, le=10485760)
    joseph_request_timeout_seconds: float = Field(default=120.0, gt=0, le=3600)
    joseph_cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.joseph_cors_origins.split(",")
            if origin.strip()
        ]


settings = Settings()
