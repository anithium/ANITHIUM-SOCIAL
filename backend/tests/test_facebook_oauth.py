from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException

from app.api.routes.facebook import (
    _REQUIRED_PERMISSIONS,
    _build_authorization_url,
    _eligible_pages,
    _extract_verified_permissions,
    _next_page_cursor,
)
from app.core.config import settings


def test_facebook_authorization_url_requests_page_permissions(monkeypatch) -> None:
    monkeypatch.setattr(settings, "meta_app_id", "123456789")
    monkeypatch.setattr(settings, "meta_facebook_redirect_uri", "https://api.example.com/api/v1/integrations/facebook/callback")
    monkeypatch.setattr(settings, "meta_graph_api_version", "v27.0")

    parsed = urlparse(_build_authorization_url("signed-state"))
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "www.facebook.com"
    assert parsed.path == "/v27.0/dialog/oauth"
    assert query["client_id"] == ["123456789"]
    assert query["redirect_uri"] == ["https://api.example.com/api/v1/integrations/facebook/callback"]
    assert set(query["scope"][0].split(",")) == _REQUIRED_PERMISSIONS
    assert query["state"] == ["signed-state"]


def test_facebook_permission_extraction_returns_verified_scopes() -> None:
    assert _extract_verified_permissions({
        "data": {
            "is_valid": True,
            "scopes": ["pages_show_list", "pages_manage_posts", "pages_read_engagement", "read_insights", None],
        },
    }) == {"pages_show_list", "pages_manage_posts", "pages_read_engagement", "read_insights"}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"data": {"is_valid": False, "scopes": ["pages_manage_posts"]}},
        {"data": {"is_valid": True}},
        {"data": {"is_valid": True, "scopes": "pages_manage_posts"}},
    ],
)
def test_facebook_permission_extraction_rejects_unverified_grants(payload) -> None:
    with pytest.raises(HTTPException) as exc:
        _extract_verified_permissions(payload)
    assert exc.value.status_code == 502


def test_page_discovery_keeps_only_pages_with_create_content_task() -> None:
    pages = _eligible_pages({
        "data": [
            {
                "id": "page-1",
                "name": "Anithium",
                "access_token": "page-token-1",
                "tasks": ["CREATE_CONTENT", "ANALYZE", "MODERATE"],
            },
            {
                "id": "page-2",
                "name": "Read-only Page",
                "access_token": "page-token-2",
                "tasks": ["ANALYZE", "ADVERTISE"],
            },
            {
                "id": "page-3",
                "name": "Incomplete Page",
                "tasks": ["CREATE_CONTENT", "ANALYZE"],
            },
        ],
    })

    assert pages == [{
        "id": "page-1",
        "name": "Anithium",
        "access_token": "page-token-1",
    }]


def test_page_discovery_rejects_invalid_payload() -> None:
    with pytest.raises(HTTPException) as exc:
        _eligible_pages({"data": "not-a-list"})
    assert exc.value.status_code == 502


def test_page_discovery_accepts_only_complete_page_credentials() -> None:
    assert _eligible_pages({"data": [{
        "id": "page-1",
        "name": "Anithium",
        "access_token": "secret",
        "tasks": ["CREATE_CONTENT", "ANALYZE"],
    }]}) == [{
        "id": "page-1",
        "name": "Anithium",
        "access_token": "secret",
    }]


def test_facebook_page_cursor_is_extracted_without_following_external_urls() -> None:
    assert _next_page_cursor({
        "paging": {"cursors": {"after": "opaque-cursor-2"}, "next": "https://attacker.example/"},
    }) == "opaque-cursor-2"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"paging": None},
        {"paging": {"cursors": None}},
        {"paging": {"cursors": {"after": ""}}},
        {"paging": {"cursors": {"after": 123}}},
    ],
)
def test_facebook_page_cursor_handles_missing_or_invalid_values(payload) -> None:
    assert _next_page_cursor(payload) is None
