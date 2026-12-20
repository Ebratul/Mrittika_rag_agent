from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    agent_token: SecretStr = Field(min_length=32)
    backend_api_url: str = "http://localhost:4000/api/v1"
    catalog_ttl_seconds: int = Field(default=120, ge=10)
    log_level: str = "info"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # read from the environment
