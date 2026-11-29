from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App configuration, read from environment variables and backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    database_url: str = "postgresql+psycopg://jobs:jobs@localhost:5432/jobs"
    test_database_url: str = "postgresql+psycopg://jobs:jobs@localhost:5432/jobs_test"

    # IMAP (read-only)
    imap_host: str = "imap.gmail.com"
    imap_user: str = ""
    imap_password: SecretStr = SecretStr("")
    imap_folder: str = "[Gmail]/All Mail"

    # Claude
    anthropic_api_key: SecretStr = SecretStr("")
    llm_model: str = "claude-haiku-5-5"
    llm_max_emails_per_scan: int = 200
    llm_input_usd_per_mtok: float = 0.0
    llm_output_usd_per_mtok: float = 0.0

    # Matching
    ghost_days: int = 21


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
