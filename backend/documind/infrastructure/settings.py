from pathlib import Path

from pydantic import Field, SecretStr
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
