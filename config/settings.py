from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # GigaChat credentials
    gigachat_client_id: str = ""
    gigachat_auth_key: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000

    # LLM
    max_message_length: int = 1000
    chat_timeout_seconds: int = 60
    chat_max_retries: int = 3

    # Cache TTL in seconds (default 10 minutes)
    cache_ttl: int = 600

    # SSL verification (False for corporate proxy with self-signed certs)
    verify_ssl: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
