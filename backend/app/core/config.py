from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Anithium Social"
    app_env: str = "development"
    app_secret_key: str = "development-only-change-me"
    app_encryption_key: str = ""
    access_token_expire_minutes: int = 30
    auth_cookie_name: str = "anithium_access"
    auth_cookie_secure: bool = False
    database_url: str = "postgresql+asyncpg://anithium:change-this-local-password@localhost:5436/anithium_social"
    redis_url: str = "redis://localhost:6380/0"
    frontend_url: str = "http://localhost:3001"
    api_cors_origins: str = "http://localhost:3001"

    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = "http://localhost:8001/api/v1/integrations/instagram/callback"
    instagram_graph_api_version: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
