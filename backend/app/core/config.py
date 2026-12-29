from functools import lru_cache
import re

from cryptography.fernet import Fernet
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Anithium Social"
    app_env: str = "development"
    app_secret_key: str = "development-only-change-me"
    app_encryption_key: str = ""
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 30
    refresh_cookie_name: str = "anithium_refresh"
    auth_cookie_name: str = "anithium_access"
    auth_cookie_secure: bool = False
    database_url: str = "postgresql+asyncpg://anithium:change-this-local-password@localhost:5436/anithium_social"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout_seconds: int = 30
    redis_url: str = "redis://localhost:6380/0"
    frontend_url: str = "http://localhost:3001"
    api_cors_origins: str = "http://localhost:3001"
    trusted_proxy_ips: str = ""
    media_storage_path: str = "/app/uploads"
    public_api_base_url: str = ""
    media_max_file_size_bytes: int = 104857600

    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = "http://localhost:8001/api/v1/integrations/instagram/callback"
    meta_facebook_redirect_uri: str = "http://localhost:8001/api/v1/integrations/facebook/callback"
    meta_login_config_id: str = ""
    meta_graph_api_version: str = "v27.0"

    linkedin_client_id: str = ""
    linkedin_client_secret: str = ""
    linkedin_redirect_uri: str = "http://localhost:8001/api/v1/integrations/linkedin/callback"
    linkedin_api_version: str = "202611"

    x_client_id: str = ""
    x_client_secret: str = ""
    x_redirect_uri: str = "http://localhost:8001/api/v1/integrations/x/callback"
    x_publishing_enabled: bool = False
    x_allow_url_posts: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def validate_security_and_capacity(self) -> "Settings":
        if self.app_env.lower() == "production":
            if len(self.app_secret_key) < 32 or self.app_secret_key == "development-only-change-me":
                raise ValueError("APP_SECRET_KEY must be a unique secret of at least 32 characters in production")
            if not self.auth_cookie_secure:
                raise ValueError("AUTH_COOKIE_SECURE must be true in production")
            if not self.frontend_url.startswith("https://"):
                raise ValueError("FRONTEND_URL must use HTTPS in production")
            if "change-this-local-password" in self.database_url:
                raise ValueError("DATABASE_URL must use a unique production database password")
            if not self.app_encryption_key:
                raise ValueError("APP_ENCRYPTION_KEY is required in production")
            if not self.public_api_base_url.startswith("https://"):
                raise ValueError("PUBLIC_API_BASE_URL must use HTTPS in production")
            try:
                Fernet(self.app_encryption_key.encode())
            except (ValueError, TypeError) as exc:
                raise ValueError("APP_ENCRYPTION_KEY must be a valid Fernet key") from exc
            if self.frontend_url not in self.cors_origins:
                raise ValueError("API_CORS_ORIGINS must include the exact FRONTEND_URL")

        if not re.fullmatch(r"v\d+\.\d+", self.meta_graph_api_version):
            raise ValueError("META_GRAPH_API_VERSION must use the format vNN.NN")
        if len(self.linkedin_api_version) != 6 or not self.linkedin_api_version.isdigit():
            raise ValueError("LINKEDIN_API_VERSION must use the format YYYYMM")
        if self.meta_login_config_id and not self.meta_login_config_id.isdigit():
            raise ValueError("META_LOGIN_CONFIG_ID must contain digits only")

        if self.media_max_file_size_bytes < 1_048_576 or self.media_max_file_size_bytes > 524_288_000:
            raise ValueError("MEDIA_MAX_FILE_SIZE_BYTES must be between 1 MiB and 500 MiB")
        if self.db_pool_size < 1 or self.db_pool_size > 50:
            raise ValueError("DB_POOL_SIZE must be between 1 and 50")
        if self.db_max_overflow < 0 or self.db_max_overflow > 100:
            raise ValueError("DB_MAX_OVERFLOW must be between 0 and 100")
        if self.db_pool_timeout_seconds < 1 or self.db_pool_timeout_seconds > 120:
            raise ValueError("DB_POOL_TIMEOUT_SECONDS must be between 1 and 120")
        if self.refresh_token_expire_days < 1 or self.refresh_token_expire_days > 90:
            raise ValueError("REFRESH_TOKEN_EXPIRE_DAYS must be between 1 and 90")
        if self.access_token_expire_minutes < 5 or self.access_token_expire_minutes > 1440:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be between 5 and 1440")
        return self

    @property
    def trusted_proxy_ip_list(self) -> set[str]:
        return {ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip()}

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
