from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://annexa:password@127.0.0.1:5432/annexa_dev"
    redis_url: str = "redis://127.0.0.1:6379/0"

    jwt_secret: str = "super_secret_dev_key_change_me_in_production"
    jwt_algorithm: str = "HS256"
    jwt_access_expires_minutes: int = 15

    gemini_api_key: str = "dummy_local_key"

    github_webhook_secret: str = "dev_github_webhook_secret"
    max_webhook_bytes: int = 1_048_576  # 1 MiB request size limit

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
