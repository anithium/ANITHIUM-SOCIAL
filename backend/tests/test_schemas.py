import pytest
from pydantic import ValidationError

from app.schemas.auth import RegisterRequest, SessionResponse, WorkspaceCreateRequest


def test_session_response_does_not_expose_access_token() -> None:
    assert "access_token" not in SessionResponse.model_fields
    assert "token_type" not in SessionResponse.model_fields


def test_registration_normalizes_optional_full_name() -> None:
    payload = RegisterRequest(
        email="USER@example.com",
        password="strong-password-123",
        full_name="   ",
        workspace_name="  Studio  ",
    )
    assert payload.full_name is None
    assert payload.workspace_name == "Studio"


def test_workspace_name_rejects_whitespace_only_value() -> None:
    with pytest.raises(ValidationError):
        WorkspaceCreateRequest(name="   ")


def test_workspace_name_is_trimmed() -> None:
    assert WorkspaceCreateRequest(name="  Studio  ").name == "Studio"
