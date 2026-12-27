import os
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_env = os.getenv("APP_ENV", "local")


class Settings(BaseSettings):
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str

    @property
    def DATABASE_URL(self) -> str:
        password = quote_plus(self.POSTGRES_PASSWORD)
        return f"postgresql+asyncpg://{self.POSTGRES_USER}:{password}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    groq_api_key: str
    groq_model: str = "openai/gpt-oss-120b"
    groq_model_fast: str = "openai/gpt-oss-20b"

    app_url: str = "http://localhost:8000"
    allowed_origins: str = "*"

    serper_api_key: str
    news_page_num: int = Field(
        default_factory=lambda: 30 if os.getenv("APP_ENV") == "desktop" else 12
    )
    resend_api_key: str
    newsapi_key: str

    LANGFUSE_PUBLIC_KEY: str
    LANGFUSE_SECRET_KEY: str
    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"

    google_client_id: str
    google_client_secret: str
    resend_from_email: str = "onboarding@resend.dev"

    app_name: str = "Newsletter AI Digest"
    log_level: str = "INFO"
    SECRET_KEY: str
    model_config = SettingsConfigDict(
        env_file=None if _env in ("offline", "desktop") else f".env.{_env}",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


def get_settings():
    return Settings()
