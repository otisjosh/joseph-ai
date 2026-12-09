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
    ollama_embed_model: str = "nomic-embed-text"
    openai_embed_model: str = "text-embedding-3-small"

    # Conversation storage and retention. Retention 0 keeps conversations until
    # they are deleted explicitly.
    joseph_database_path: Path = Path("data/joseph.db")
    joseph_database_url: str = ""
    joseph_retention_days: int = Field(default=30, ge=0, le=3650)
    joseph_history_limit: int = Field(default=20, ge=1, le=100)

    # Knowledge base. Retrieval only uses documents embedded with the model
    # selected for the active provider.
    joseph_knowledge_enabled: bool = True
    joseph_knowledge_chunks: int = Field(default=4, ge=1, le=20)
    joseph_knowledge_min_score: float = Field(default=0.25, ge=0.0, le=1.0)
    joseph_chunk_chars: int = Field(default=1200, ge=200, le=8000)
    joseph_chunk_overlap: int = Field(default=200, ge=0, le=2000)
    joseph_max_document_bytes: int = Field(default=262144, ge=1024, le=5242880)
    joseph_max_upload_bytes: int = Field(default=2097152, ge=1024, le=26214400)
    joseph_max_document_chunks: int = Field(default=400, ge=1, le=5000)

    # Scanned PDFs fall back to OCR when the text layer is empty. OCR runs
    # locally and is capped so one upload cannot occupy the server indefinitely.
    joseph_ocr_enabled: bool = True
    joseph_ocr_min_chars: int = Field(default=40, ge=0, le=10000)
    joseph_ocr_max_pages: int = Field(default=10, ge=1, le=100)
    joseph_ocr_dpi: int = Field(default=200, ge=100, le=400)
    joseph_ocr_language: str = Field(default="eng", pattern=r"^[a-z]{3}(\+[a-z]{3})*$")

    # Tool calling. Tools are read-only and run inside the server process.
    joseph_tools_enabled: bool = True
    joseph_max_tool_rounds: int = Field(default=3, ge=1, le=8)

    # Web and academic search. Web search stays off until a provider is set.
    joseph_search_provider: Literal["none", "tavily", "searxng"] = "none"
    joseph_search_api_key: str = ""
    joseph_search_base_url: str = ""
    joseph_search_results: int = Field(default=4, ge=1, le=8)
    joseph_search_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    joseph_academic_search_enabled: bool = False
    joseph_academic_base_url: str = "https://api.semanticscholar.org"

    # Deep research. The workflow plans queries, gathers sources, and writes a
    # cited brief. Every step is read-only and bounded by these limits.
    joseph_research_enabled: bool = True
    joseph_research_max_queries: int = Field(default=3, ge=1, le=6)
    joseph_research_max_sources: int = Field(default=12, ge=1, le=30)
    joseph_research_max_context_chars: int = Field(default=12000, ge=2000, le=40000)

    # Request controls. A rate limit of 0 disables it.
    joseph_rate_limit_per_minute: int = Field(default=60, ge=0, le=10000)
    joseph_max_concurrent_requests: int = Field(default=16, ge=1, le=1000)
    joseph_max_request_bytes: int = Field(default=3145728, ge=1024, le=10485760)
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
