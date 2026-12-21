import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_production_rejects_insecure_cookie() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_secret_key="a-unique-secret-with-more-than-32-characters",
            auth_cookie_secure=False,
            _env_file=None,
        )


def test_production_rejects_weak_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_secret_key="short",
            auth_cookie_secure=True,
            _env_file=None,
        )


def test_production_accepts_secure_configuration() -> None:
    settings = Settings(
        app_env="production",
        app_secret_key="a-unique-secret-with-more-than-32-characters",
        auth_cookie_secure=True,
        _env_file=None,
    )
    assert settings.auth_cookie_secure is True
