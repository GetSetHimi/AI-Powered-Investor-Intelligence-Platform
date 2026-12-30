from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    environment: Literal["local", "production"] = "production"
    database_url: SecretStr
    organization: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    pool_size: int = Field(5, ge=1, le=50)
    max_upload_bytes: int = Field(10_485_760, ge=1024, le=52428800)
    max_pages: int = Field(200, ge=1)
    timeout_seconds: int = Field(15, ge=1, le=120)
    model_dir: str | None = None
    enable_azure: bool = False
    queue_limit: int = Field(100, ge=1)
    lease_seconds: int = Field(90, ge=6)
    max_attempts: int = Field(4, ge=1, le=12)
    parser_timeout: int = Field(240, ge=5, le=1800)
    blob_connection: SecretStr | None = None
    blob_container: str = "reports"
    vision_deployment: str | None = None
    embedding_revision: str = Field("v1", pattern=r"^[\w.-]{1,64}$")
    redis_url: SecretStr | None = None


class Settings(WorkerSettings):
    jwt_secret: SecretStr = Field(min_length=32)
    operator: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    multi_tenant: bool = True
    requests_per_minute: int = Field(60, ge=1)
    retrieval_mode: Literal["keyword", "vector", "hybrid", "reranked"] = "keyword"
    search_provider: Literal["postgres", "azure"] = "postgres"
    context_tokens: int = Field(1800, ge=128, le=8192)
    max_candidates: int = Field(20000, ge=10, le=100000)
    rerank_depth: int = Field(24, ge=5, le=100)
    research_concurrency: int = Field(2, ge=1, le=8)
    response_cache_ttl: int = Field(60, ge=0, le=3600)
