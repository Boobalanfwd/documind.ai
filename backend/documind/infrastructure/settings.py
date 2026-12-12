from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit

from psycopg.conninfo import make_conninfo
from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    qdrant_url: AnyHttpUrl | None = None
    postgres_user: str | None = None
    postgres_db: str | None = None
    postgres_password: SecretStr | None = Field(default=None, min_length=1)
    redis_password: SecretStr | None = Field(default=None, min_length=1)
    qdrant_api_key: SecretStr = Field(min_length=1)
    postgres_port: int = Field(default=15432, ge=1, le=65535)
    redis_port: int = Field(default=16379, ge=1, le=65535)
    qdrant_port: int = Field(default=16333, ge=1, le=65535)
    minio_port: int = Field(default=19000, ge=1, le=65535)
    probe_timeout_seconds: float = Field(default=3, gt=0, le=10)

    @model_validator(mode="after")
    def validate_connections(self) -> "Settings":
        if self.database_url is None and not all(
            (self.postgres_user, self.postgres_db, self.postgres_password)
        ):
            raise ValueError("set DATABASE_URL or the local POSTGRES_* credentials")
        if self.redis_url is None:
            if not self.redis_password:
                raise ValueError("set REDIS_URL or the local REDIS_PASSWORD")
        else:
            parsed = urlsplit(self.redis_url.get_secret_value())
            if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
                raise ValueError("REDIS_URL must use redis:// or rediss://")
        return self

    def postgres_conninfo(self) -> str:
        if self.database_url is not None:
            return self.database_url.get_secret_value()
        assert self.postgres_password is not None
        return make_conninfo(
            host="127.0.0.1",
            port=self.postgres_port,
            dbname=self.postgres_db,
            user=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
        )

    def redis_connection_url(self, local_database: int) -> str:
        if self.redis_url is not None:
            return self.redis_url.get_secret_value()
        assert self.redis_password is not None
        password = quote(self.redis_password.get_secret_value(), safe="")
        return f"redis://:{password}@127.0.0.1:{self.redis_port}/{local_database}"


class LLMSettings(BaseSettings):
    """Configured independently so the CLI can run without the infrastructure stack."""

    model_config = Settings.model_config.copy()
    app_env: Literal["development", "test", "production"] = "development"
    dev_generation_enabled: bool = False
    llm_provider: Literal["openai", "gemini", "ollama"] = "openai"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str = Field(default="gemini-2.5-flash", min_length=1)
    openai_model: str = Field(default="gpt-4.1-mini", min_length=1)
    ollama_model: str = Field(default="llama3.2:3b", min_length=1)
    ollama_host: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    llm_max_output_tokens: int = Field(
        default_factory=lambda data: 2048 if data["llm_provider"] == "gemini" else 512,
        ge=1,
        le=8192,
    )
    llm_temperature: float | None = Field(default=None, ge=0, le=2)
    llm_timeout_seconds: float = Field(default=60, gt=0, le=300)
    llm_retries: int = Field(default=1, ge=0, le=3)
    llm_input_cost_per_million_tokens: float | None = Field(default=None, ge=0)
    llm_output_cost_per_million_tokens: float | None = Field(default=None, ge=0)


class EmbeddingSettings(BaseSettings):
    """Settings for embeddings stay independent from chatbot generation options."""

    model_config = Settings.model_config.copy()
    embedding_provider: Literal["openai", "gemini", "model2vec"] = "openai"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    embedding_model: str = Field(default="text-embedding-3-small", min_length=1)
    embedding_dimensions: int = Field(default=1536, ge=1)
    local_embedding_model: str = Field(default="minishlab/potion-base-8M", min_length=1)
    qdrant_url: AnyHttpUrl | None = None
    qdrant_host: str = "127.0.0.1"
    qdrant_port: int = Field(default=16333, ge=1, le=65535)
    qdrant_https: bool = False
    qdrant_api_key: SecretStr | None = None
    vector_collection: str = Field(default="documind_demo", min_length=1)
    embedding_timeout_seconds: float = Field(default=60, gt=0, le=300)
    embedding_cost_per_million_tokens: float | None = Field(default=None, ge=0)


class RAGSettings(BaseSettings):
    """Retrieval and context bounds for the local PDF question-answering flow."""

    model_config = Settings.model_config.copy()
    rag_chunk_size_tokens: int = Field(default=512, ge=1, le=4096)
    rag_chunk_overlap_tokens: int = Field(default=64, ge=0, le=1024)
    rag_top_k: int = Field(default=5, ge=1, le=50)
    rag_context_budget_tokens: int = Field(default=3000, ge=1, le=32000)
    rag_history_token_budget: int = Field(default=1200, ge=1, le=8000)
    rag_min_relevance_score: float = Field(default=0.15, ge=-1, le=1)
    rag_chunk_tokenizer_model: str = Field(default="text-embedding-3-small", min_length=1)
    rag_context_tokenizer_model: str = Field(default="gpt-4.1-mini", min_length=1)
    rag_collection: str = Field(default="documind_rag", min_length=1)
    rag_advanced_collection: str = Field(default="documind_rag_advanced", min_length=1)
    rag_child_chunk_size_tokens: int = Field(default=128, ge=16, le=1024)
    rag_child_chunk_overlap_tokens: int = Field(default=32, ge=0, le=256)
    rag_parent_child_enabled: bool = True
    rag_strategy: Literal["dense", "hybrid"] = "hybrid"
    rag_candidate_limit: int = Field(default=20, ge=1, le=200)
    rag_context_top_k: int = Field(default=5, ge=1, le=50)
    rag_rrf_constant: int = Field(default=60, ge=1, le=200)
    rag_bm25_max_corpus_points: int = Field(default=10000, ge=1, le=100000)
    rag_query_variants: int = Field(default=3, ge=1, le=3)
    rag_query_rewriting_enabled: bool = True
    rag_context_compression_enabled: bool = False
    rag_reranker_enabled: bool = False
    rag_reranker_model: str = Field(default="BAAI/bge-reranker-v2-m3", min_length=1)
    rag_validation_attempts: int = Field(default=2, ge=1, le=2)
    rag_strict_extractive_mode: bool = False
    rag_max_pdf_bytes: int = Field(default=50 * 1024 * 1024, ge=1)
    rag_max_pdf_pages: int = Field(default=1000, ge=1)

    @model_validator(mode="after")
    def validate_chunk_overlap(self) -> "RAGSettings":
        if self.rag_chunk_overlap_tokens >= self.rag_chunk_size_tokens:
            raise ValueError("chunk overlap must be smaller than chunk size")
        if self.rag_child_chunk_overlap_tokens >= self.rag_child_chunk_size_tokens:
            raise ValueError("child chunk overlap must be smaller than child chunk size")
        if self.rag_context_top_k > self.rag_candidate_limit:
            raise ValueError("context top-k cannot exceed candidate limit")
        return self


class DocumentSettings(BaseSettings):
    """Bounds and storage credentials for document ingestion."""

    model_config = Settings.model_config.copy()
    minio_root_user: str = "documind-local"
    minio_root_password: SecretStr = Field(default=SecretStr("local-only-change-me"), min_length=1)
    object_endpoint: str = "http://127.0.0.1:19000"
    object_access_key_id: SecretStr | None = Field(default=None, min_length=1)
    object_secret_access_key: SecretStr | None = Field(default=None, min_length=1)
    object_region: str = "us-east-1"
    document_bucket: str = "documind-documents"
    app_env: Literal["development", "test", "production"] = "development"
    document_max_upload_bytes: int = Field(default=50 * 1024 * 1024, ge=1)
    malware_scan_enabled: bool = False
    malware_scan_host: str = "127.0.0.1"
    malware_scan_port: int = Field(default=3310, ge=1, le=65535)
    malware_scan_timeout_seconds: float = Field(default=10, gt=0, le=120)
    document_max_pdf_pages: int = Field(default=1000, ge=1)
    document_max_image_pixels: int = Field(default=40_000_000, ge=1, le=100_000_000)
    document_chunk_size_tokens: int = Field(default=512, ge=1, le=4096)
    document_chunk_overlap_tokens: int = Field(default=64, ge=0, le=1024)
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    @model_validator(mode="after")
    def validate_object_credentials(self) -> "DocumentSettings":
        if (self.object_access_key_id is None) != (self.object_secret_access_key is None):
            raise ValueError("set both OBJECT_ACCESS_KEY_ID and OBJECT_SECRET_ACCESS_KEY")
        return self

    @model_validator(mode="after")
    def validate_document_overlap(self) -> "DocumentSettings":
        if self.document_chunk_overlap_tokens >= self.document_chunk_size_tokens:
            raise ValueError("chunk overlap must be smaller than chunk size")
        return self

    @model_validator(mode="after")
    def validate_malware_scan(self) -> "DocumentSettings":
        if self.app_env == "production" and not self.malware_scan_enabled:
            raise ValueError("production_malware_scanning_required")
        return self


class AuthSettings(BaseSettings):
    model_config = Settings.model_config.copy()
    app_env: Literal["development", "test", "production"] = "development"
    auth_secret_key: SecretStr = Field(
        default=SecretStr("development-only-change-this-key-to-a-random-secret"), min_length=32
    )
    auth_access_token_minutes: int = Field(default=1440, ge=5, le=1440)
    auth_refresh_token_days: int = Field(default=30, ge=1, le=90)
    auth_rate_limit_per_minute: int = Field(default=60, ge=1, le=1000)
    api_rate_limit_per_minute: int = Field(default=120, ge=1, le=5000)
    upload_rate_limit_per_minute: int = Field(default=10, ge=1, le=500)
    rag_rate_limit_per_minute: int = Field(default=30, ge=1, le=1000)
    cors_allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    def validate_production_secret(self) -> None:
        if self.app_env == "production" and self.auth_secret_key.get_secret_value().startswith(
            "development-only-"
        ):
            raise ValueError("production_auth_secret_required")
