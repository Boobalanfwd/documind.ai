from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )
    postgres_user: str
    postgres_db: str
    postgres_password: SecretStr = Field(min_length=1)
    redis_password: SecretStr = Field(min_length=1)
    qdrant_api_key: SecretStr = Field(min_length=1)
    postgres_port: int = Field(ge=1, le=65535)
    redis_port: int = Field(ge=1, le=65535)
    qdrant_port: int = Field(ge=1, le=65535)
    minio_port: int = Field(ge=1, le=65535)
    probe_timeout_seconds: float = Field(default=3, gt=0, le=10)


class LLMSettings(BaseSettings):
    """Configured independently so the CLI can run without the infrastructure stack."""

    model_config = Settings.model_config.copy()
    app_env: Literal["development", "test", "production"] = "development"
    dev_generation_enabled: bool = False
    llm_provider: Literal["openai", "ollama"] = "openai"
    openai_api_key: SecretStr | None = None
    openai_model: str = Field(default="gpt-4.1-mini", min_length=1)
    ollama_model: str = Field(default="llama3.2:3b", min_length=1)
    ollama_host: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    llm_max_output_tokens: int = Field(default=512, ge=1, le=8192)
    llm_temperature: float | None = Field(default=None, ge=0, le=2)
    llm_timeout_seconds: float = Field(default=60, gt=0, le=300)
    llm_retries: int = Field(default=1, ge=0, le=3)


class EmbeddingSettings(BaseSettings):
    """Settings for embeddings stay independent from chatbot generation options."""

    model_config = Settings.model_config.copy()
    embedding_provider: Literal["openai", "model2vec"] = "openai"
    openai_api_key: SecretStr | None = None
    embedding_model: str = Field(default="text-embedding-3-small", min_length=1)
    embedding_dimensions: int = Field(default=1536, ge=1)
    local_embedding_model: str = Field(default="minishlab/potion-base-8M", min_length=1)
    qdrant_host: str = "127.0.0.1"
    qdrant_port: int = Field(default=16333, ge=1, le=65535)
    qdrant_api_key: SecretStr | None = None
    vector_collection: str = Field(default="documind_demo", min_length=1)
    embedding_timeout_seconds: float = Field(default=60, gt=0, le=300)


class RAGSettings(BaseSettings):
    """Retrieval and context bounds for the local PDF question-answering flow."""

    model_config = Settings.model_config.copy()
    rag_chunk_size_tokens: int = Field(default=512, ge=1, le=4096)
    rag_chunk_overlap_tokens: int = Field(default=64, ge=0, le=1024)
    rag_top_k: int = Field(default=5, ge=1, le=50)
    rag_context_budget_tokens: int = Field(default=3000, ge=1, le=32000)
    rag_min_relevance_score: float = Field(default=0.15, ge=-1, le=1)
    rag_chunk_tokenizer_model: str = Field(default="text-embedding-3-small", min_length=1)
    rag_context_tokenizer_model: str = Field(default="gpt-4.1-mini", min_length=1)
    rag_collection: str = Field(default="documind_rag", min_length=1)
    rag_max_pdf_bytes: int = Field(default=50 * 1024 * 1024, ge=1)
    rag_max_pdf_pages: int = Field(default=1000, ge=1)

    @model_validator(mode="after")
    def validate_chunk_overlap(self) -> "RAGSettings":
        if self.rag_chunk_overlap_tokens >= self.rag_chunk_size_tokens:
            raise ValueError("chunk overlap must be smaller than chunk size")
        return self
