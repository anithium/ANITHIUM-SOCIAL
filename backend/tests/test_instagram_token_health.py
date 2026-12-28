from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.instagram_token_health import (
    normalize_debug_token,
    system_user_token_refresh_due,
    token_requires_reauthorization,
)
from app.worker import (
    account_token_snapshot_matches,
    token_health_checkpoint_is_current,
)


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
    assert token_requires_reauthorization({"is_valid": True, "expires_at": expired}, now)


def test_token_remains_valid_when_expiry_is_in_future() -> None:
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    future = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert not token_requires_reauthorization(
        {"is_valid": True, "expires_at": future, "data_access_expires_at": None}, now
    )


def test_token_requires_aware_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        token_requires_reauthorization({"is_valid": True}, datetime(2026, 12, 28))


def test_refresh_due_only_for_expiring_system_user_tokens() -> None:
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    soon = datetime(2027, 1, 2, tzinfo=timezone.utc)
    later = datetime(2027, 1, 10, tzinfo=timezone.utc)
    assert system_user_token_refresh_due("SYSTEM_USER", soon, now)
    assert not system_user_token_refresh_due("USER", soon, now)
    assert not system_user_token_refresh_due("SYSTEM_USER", later, now)
    assert not system_user_token_refresh_due("SYSTEM_USER", None, now)


def test_refresh_due_rejects_naive_expiry() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        system_user_token_refresh_due(
            "SYSTEM_USER", datetime(2027, 1, 2), datetime(2026, 12, 28, tzinfo=timezone.utc)
        )


def test_stale_token_health_result_is_rejected_after_oauth_reconnect() -> None:
    inspected = SimpleNamespace(access_token_encrypted="old-encrypted-token")
    current = SimpleNamespace(access_token_encrypted="new-encrypted-token")
    assert not account_token_snapshot_matches(current, inspected)


def test_token_health_result_matches_unchanged_account_credential() -> None:
    inspected = SimpleNamespace(access_token_encrypted="same-encrypted-token")
    current = SimpleNamespace(access_token_encrypted="same-encrypted-token")
    assert account_token_snapshot_matches(current, inspected)


def test_token_health_checkpoint_rejects_reconnected_credential() -> None:
    inspected = SimpleNamespace(access_token_encrypted="old-token")
    current = SimpleNamespace(
        access_token_encrypted="new-token",
        status="active",
    )
    assert not token_health_checkpoint_is_current(current, inspected)


def test_token_health_checkpoint_rejects_disconnected_account() -> None:
    inspected = SimpleNamespace(access_token_encrypted="same-token")
    current = SimpleNamespace(
        access_token_encrypted="same-token",
        status="disconnected",
    )
    assert not token_health_checkpoint_is_current(current, inspected)


def test_token_health_checkpoint_accepts_same_active_credential() -> None:
    inspected = SimpleNamespace(access_token_encrypted="same-token")
    current = SimpleNamespace(
        access_token_encrypted="same-token",
        status="active",
    )
    assert token_health_checkpoint_is_current(current, inspected)
