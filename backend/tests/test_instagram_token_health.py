from datetime import datetime, timezone

import pytest

from app.services.instagram_token_health import normalize_debug_token, token_requires_reauthorization


def test_normalize_debug_token_extracts_expiry_and_scopes() -> None:
    payload = {
        "data": {
            "is_valid": True,
            "type": "SYSTEM_USER",
            "scopes": ["instagram_basic", "instagram_content_publish"],
            "expires_at": 1_800_000_000,
            "data_access_expires_at": 1_810_000_000,
            "user_id": "must-not-be-returned",
        }
    }

    result = normalize_debug_token(payload)

    assert result["is_valid"] is True
    assert result["token_type"] == "SYSTEM_USER"
    assert result["scopes"] == ["instagram_basic", "instagram_content_publish"]
    assert result["expires_at"] == datetime.fromtimestamp(1_800_000_000, timezone.utc)
    assert result["data_access_expires_at"] == datetime.fromtimestamp(1_810_000_000, timezone.utc)
    assert "user_id" not in result


def test_normalize_debug_token_rejects_incomplete_payload() -> None:
    with pytest.raises(ValueError, match="incomplete"):
        normalize_debug_token({"data": {"scopes": []}})


def test_token_requires_reauthorization_for_invalid_token() -> None:
    assert token_requires_reauthorization({"is_valid": False})


def test_token_requires_reauthorization_when_expiry_has_passed() -> None:
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    expired = datetime(2026, 12, 27, tzinfo=timezone.utc)

    assert token_requires_reauthorization(
        {"is_valid": True, "expires_at": expired}, now
    )


def test_token_remains_valid_when_expiry_is_in_future() -> None:
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    future = datetime(2027, 1, 1, tzinfo=timezone.utc)

    assert not token_requires_reauthorization(
        {"is_valid": True, "expires_at": future, "data_access_expires_at": None}, now
    )


def test_token_requires_aware_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        token_requires_reauthorization({"is_valid": True}, datetime(2026, 12, 28))
