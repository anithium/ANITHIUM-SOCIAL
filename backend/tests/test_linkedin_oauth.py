from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException

from app.api.routes.linkedin import (
    _REQUESTED_SCOPES,
    _build_authorization_url,
    _parse_member_profile,
    _parse_token_payload,
)
from app.core.config import settings


def test_linkedin_authorization_url_requests_minimum_member_scopes(monkeypatch) -> None:
    monkeypatch.setattr(settings, "linkedin_client_id", "linkedin-client")
    monkeypatch.setattr(settings, "linkedin_redirect_uri", "https://api.example.com/api/v1/integrations/linkedin/callback")

    parsed = urlparse(_build_authorization_url("signed-state"))
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "www.linkedin.com"
    assert parsed.path == "/oauth/v2/authorization"
    assert query["client_id"] == ["linkedin-client"]
    assert query["redirect_uri"] == ["https://api.example.com/api/v1/integrations/linkedin/callback"]
    assert set(query["scope"][0].split()) == _REQUESTED_SCOPES
    assert query["state"] == ["signed-state"]
    assert "r_member_social" not in query["scope"][0]
    assert "w_organization_social" not in query["scope"][0]


def test_linkedin_token_payload_parses_expiry_refresh_token_and_scopes() -> None:
    token, expires, refresh, scopes = _parse_token_payload({
        "access_token": "access-secret",
        "expires_in": 3600,
        "refresh_token": "refresh-secret",
        "scope": "openid profile w_member_social",
    })
    assert token == "access-secret"
    assert expires == 3600
    assert refresh == "refresh-secret"
    assert scopes == {"openid", "profile", "w_member_social"}


def test_linkedin_token_payload_uses_requested_scopes_when_provider_omits_scope() -> None:
    token, expires, refresh, scopes = _parse_token_payload({
        "access_token": "access-secret",
        "expires_in": 3600,
    })
    assert token == "access-secret"
    assert expires == 3600
    assert refresh is None
    assert scopes == _REQUESTED_SCOPES


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"access_token": "", "expires_in": 3600},
        {"access_token": "secret", "expires_in": 0},
        {"access_token": "secret", "expires_in": "3600"},
    ],
)
def test_linkedin_token_payload_rejects_invalid_responses(payload) -> None:
    with pytest.raises(HTTPException) as exc:
        _parse_token_payload(payload)
    assert exc.value.status_code == 502


def test_linkedin_member_profile_requires_subject_and_name() -> None:
    assert _parse_member_profile({"sub": "member-123", "name": "Anithium Admin"}) == (
        "member-123",
        "Anithium Admin",
    )


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"sub": "", "name": "Member"},
        {"sub": "member-123", "name": " "},
        {"sub": 123, "name": "Member"},
    ],
)
def test_linkedin_member_profile_rejects_incomplete_identity(payload) -> None:
    with pytest.raises(HTTPException) as exc:
        _parse_member_profile(payload)
    assert exc.value.status_code == 502
