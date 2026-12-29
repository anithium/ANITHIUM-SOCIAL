from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException

from app.api.routes.x import (
    _REQUESTED_SCOPES,
    _build_authorization_url,
    _create_pkce_pair,
    _parse_token_payload,
    _parse_x_user,
)
from app.core.config import settings


def test_x_pkce_pair_uses_s256_and_valid_verifier_lengths() -> None:
    verifier, challenge = _create_pkce_pair()
    assert 43 <= len(verifier) <= 128
    assert len(challenge) == 43
    assert verifier != challenge


def test_x_authorization_url_requests_pkce_and_minimum_scopes(monkeypatch) -> None:
    monkeypatch.setattr(settings, "x_client_id", "x-client-id")
    monkeypatch.setattr(settings, "x_redirect_uri", "https://api.example.com/api/v1/integrations/x/callback")
    _, challenge = _create_pkce_pair()

    parsed = urlparse(_build_authorization_url("signed-state", challenge))
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "x.com"
    assert parsed.path == "/i/oauth2/authorize"
    assert query["client_id"] == ["x-client-id"]
    assert query["redirect_uri"] == ["https://api.example.com/api/v1/integrations/x/callback"]
    assert query["response_type"] == ["code"]
    assert query["code_challenge"] == [challenge]
    assert query["code_challenge_method"] == ["S256"]
    assert set(query["scope"][0].split()) == _REQUESTED_SCOPES
    assert query["state"] == ["signed-state"]


def test_x_token_payload_parses_expiry_refresh_token_and_list_scopes() -> None:
    token, expires, refresh, scopes = _parse_token_payload({
        "access_token": "access-secret",
        "expires_in": 7200,
        "refresh_token": "refresh-secret",
        "scope": ["tweet.read", "tweet.write", "users.read", "media", "offline.access"],
    })
    assert token == "access-secret"
    assert expires == 7200
    assert refresh == "refresh-secret"
    assert scopes == _REQUESTED_SCOPES


def test_x_token_payload_accepts_space_delimited_scopes() -> None:
    token, expires, refresh, scopes = _parse_token_payload({
        "access_token": "access-secret",
        "expires_in": 7200,
        "scope": "tweet.read tweet.write users.read media offline.access",
    })
    assert token == "access-secret"
    assert expires == 7200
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
def test_x_token_payload_rejects_invalid_responses(payload) -> None:
    with pytest.raises(HTTPException) as exc:
        _parse_token_payload(payload)
    assert exc.value.status_code == 502


def test_x_user_parser_returns_id_and_display_name() -> None:
    assert _parse_x_user({"data": {"id": "123456", "username": "anithium"}}) == (
        "123456",
        "@anithium",
    )


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"data": {}},
        {"data": {"id": "", "username": "anithium"}},
        {"data": {"id": "123", "username": ""}},
        {"data": {"id": 123, "username": "anithium"}},
    ],
)
def test_x_user_parser_rejects_incomplete_identity(payload) -> None:
    with pytest.raises(HTTPException) as exc:
        _parse_x_user(payload)
    assert exc.value.status_code == 502
