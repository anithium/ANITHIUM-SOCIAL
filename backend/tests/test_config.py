import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings


def production_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "production",
        "app_secret_key": "a-unique-secret-with-more-than-32-characters",
        "app_encryption_key": Fernet.generate_key().decode(),
        "auth_cookie_secure": True,
        "frontend_url": "https://app.example.com",
        "public_api_base_url": "https://api.example.com",
        "api_cors_origins": "https://app.example.com",
        "database_url": "postgresql+asyncpg://app:unique-production-password@db:5432/anithium",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_production_rejects_insecure_cookie() -> None:
    with pytest.raises(ValidationError, match="AUTH_COOKIE_SECURE"):
        production_settings(auth_cookie_secure=False)


def test_production_rejects_weak_secret() -> None:
    with pytest.raises(ValidationError, match="APP_SECRET_KEY"):
        production_settings(app_secret_key="short")


def test_production_rejects_missing_encryption_key() -> None:
    with pytest.raises(ValidationError, match="APP_ENCRYPTION_KEY"):
        production_settings(app_encryption_key="")


def test_production_rejects_http_frontend() -> None:
    with pytest.raises(ValidationError, match="FRONTEND_URL"):
        production_settings(frontend_url="http://app.example.com")


def test_production_rejects_http_public_api_url() -> None:
    with pytest.raises(ValidationError, match="PUBLIC_API_BASE_URL"):
        production_settings(public_api_base_url="http://api.example.com")


def test_production_accepts_secure_configuration() -> None:
    settings = production_settings()
    assert settings.auth_cookie_secure is True
    assert settings.frontend_url == "https://app.example.com"
    assert settings.public_api_base_url == "https://api.example.com"


def test_database_pool_limits_are_validated() -> None:
    with pytest.raises(ValidationError, match="DB_POOL_SIZE"):
        Settings(db_pool_size=0, _env_file=None)
