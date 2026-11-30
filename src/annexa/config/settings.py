from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-jwt-secret-not-for-production-use-0000"
DEV_ENCRYPTION_KEY = "ZGV2LW9ubHktZW5jcnlwdGlvbi1rZXktMzJieXRlcyE="
DEV_LEDGER_KEY = "ZGV2LW9ubHktbGVkZ2VyLXNpZ25pbmcta2V5LTMyYiE"


ASYNC_SCHEME = "postgresql+asyncpg"
PLAIN_SCHEMES = {"postgres", "postgresql", "postgresql+psycopg", "postgresql+psycopg2"}
DROPPED_QUERY_KEYS = {"channel_binding", "options", "target_session_attrs"}


def normalise_database_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = ASYNC_SCHEME if parts.scheme in PLAIN_SCHEMES else parts.scheme
    if scheme != ASYNC_SCHEME:
        return url.strip()
    query: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key in DROPPED_QUERY_KEYS:
            continue
        query.append(("ssl" if key == "sslmode" else key, value))
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


type LLMProviderName = Literal["none", "gemini", "openai_compatible", "openrouter", "anthropic"]
type EmbeddingProviderName = Literal["auto", "none", "gemini", "openai_compatible", "openrouter"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    database_url: str = "postgresql+asyncpg://annexa:password@127.0.0.1:5432/annexa_dev"
    database_pool_size: int = Field(default=10, ge=1, le=100)
    redis_url: str = "redis://127.0.0.1:6379/0"

    jwt_secret: SecretStr | None = None
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_issuer: str = "annexa"
    jwt_audience: str = "annexa-api"
    jwt_access_expires_minutes: int = Field(default=15, ge=1, le=1440)

    secret_encryption_key: SecretStr | None = None
    ledger_signing_key: SecretStr | None = None
    ledger_previous_public_keys: list[str] = []
    evidence_retention_days: int | None = Field(default=None, ge=30)
    audit_retention_days: int | None = Field(default=None, ge=90)
    metrics_token: SecretStr | None = None
    sentry_dsn: SecretStr | None = None
    otel_exporter_otlp_endpoint: str | None = None

    llm_provider: LLMProviderName = "none"
    embedding_provider: EmbeddingProviderName = "auto"
    llm_timeout_seconds: float = 60.0
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "google/gemini-2.5-flash"
    openrouter_embedding_model: str = "openai/text-embedding-3-small"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-haiku-5-5"
    public_url: str = "http://localhost:8000"

    screening_mode: Literal["auto", "keyword", "llm"] = "auto"
    require_four_eyes_approval: bool = False
    rag_top_k: int = Field(default=6, ge=1, le=20)
    regulation_version: str = "2024/1689"

    github_token: SecretStr | None = None
    github_api_url: str = "https://api.github.com"
    max_webhook_bytes: int = 1_048_576
    max_request_bytes: int = 2_097_152

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True

    rate_limit_login_per_minute: int = 10
    rate_limit_llm_per_minute: int = 30

    dashboard_demo_enabled: bool | None = None
    demo_login_email: str | None = None
    mcp_scan_root: Path | None = None
    rulepack_path: Path = Path(__file__).resolve().parents[3] / "rulepacks" / "ai_act_2026.yaml"
    c2pa_signing_cert: str | None = None
    c2pa_signing_key: SecretStr | None = None
    c2pa_signing_alg: str = "es256"
    c2pa_tsa_url: str | None = None
    catalog_path: Path = Path(__file__).resolve().parents[3] / "catalog" / "ai_tools.yaml"
    frameworks_path: Path = Path(__file__).resolve().parents[3] / "catalog" / "frameworks.yaml"
    regulation_sources_path: Path = (
        Path(__file__).resolve().parents[3] / "catalog" / "regulation_sources.yaml"
    )
    regulation_watch_enabled: bool = True
    home_daily_goal: int = Field(default=3, ge=1, le=20)

    trusted_hosts: list[str] = ["*"]

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        return normalise_database_url(value)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def resolved_embedding_provider(self) -> str:
        if self.embedding_provider != "auto":
            return self.embedding_provider
        if self.llm_provider == "anthropic":
            return "none"
        return self.llm_provider

    @property
    def uses_llm_screening(self) -> bool:
        if self.screening_mode == "auto":
            return self.llm_provider != "none"
        return self.screening_mode == "llm"

    @property
    def demo_dashboard(self) -> bool:
        if self.dashboard_demo_enabled is not None:
            return self.dashboard_demo_enabled
        return not self.is_production

    def jwt_key(self) -> str:
        if self.jwt_secret is not None:
            return self.jwt_secret.get_secret_value()
        return DEV_JWT_SECRET

    def ledger_key(self) -> str:
        if self.ledger_signing_key is not None:
            return self.ledger_signing_key.get_secret_value()
        return DEV_LEDGER_KEY

    def encryption_key(self) -> str:
        if self.secret_encryption_key is not None:
            return self.secret_encryption_key.get_secret_value()
        return DEV_ENCRYPTION_KEY

    @model_validator(mode="after")
    def _require_production_secrets(self) -> Self:
        if not self.is_production:
            return self
        problems: list[str] = []
        if self.jwt_secret is None or len(self.jwt_secret.get_secret_value()) < 32:
            problems.append("JWT_SECRET must be set to at least 32 characters")
        if self.secret_encryption_key is None:
            problems.append("SECRET_ENCRYPTION_KEY must be set (Fernet key)")
        if self.ledger_signing_key is None:
            problems.append("LEDGER_SIGNING_KEY must be set (32 random bytes, base64)")
        if self.llm_provider == "gemini" and self.gemini_api_key is None:
            problems.append("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
        if self.llm_provider == "openai_compatible" and self.openai_api_key is None:
            problems.append("OPENAI_API_KEY is required when LLM_PROVIDER=openai_compatible")
        if self.llm_provider == "openrouter" and self.openrouter_api_key is None:
            problems.append("OPENROUTER_API_KEY is required when LLM_PROVIDER=openrouter")
        if self.llm_provider == "anthropic" and self.anthropic_api_key is None:
            problems.append("ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic")
        if problems:
            raise ValueError("; ".join(problems))
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
