from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Auth
    secret_key: str = "dev-secret-change-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    # Database
    database_url: str = "postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db"

    # Redis
    redis_url: str = "redis://localhost:6380/0"

    # Grok
    grok_api_key: str = ""
    grok_base_url: str = "https://api.x.ai/v1"
    grok_model_heavy: str = "grok-2-1212"
    grok_model_fast: str = "grok-3-mini"

    # Local LLM
    force_local_llm: bool = False
    local_model_name: str = "microsoft/Phi-3-mini-4k-instruct"
    local_model_device: str = "cuda"

    # CORS
    allowed_origins: str = "http://localhost:5173,http://localhost:8002"

    # App
    environment: str = "development"

    # Automatic sending. OFF by default: while off, nothing is sent automatically
    # on any path (including Gmail); items that would have been automatic are
    # routed to human review and marked "Would have been automatic".
    auto_send_enabled: bool = False

    @property
    def origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def use_grok(self) -> bool:
        return bool(self.grok_api_key) and not self.force_local_llm


@lru_cache
def get_settings() -> Settings:
    return Settings()
